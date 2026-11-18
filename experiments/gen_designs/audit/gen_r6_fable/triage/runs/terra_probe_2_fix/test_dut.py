import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


def second_step(t, d):
    sec = t & 0x7f
    minute = (t >> 7) & 0x7f
    hour = (t >> 14) & 0x3f

    if sec == 0x59:
        sec = 0
        if minute == 0x59:
            minute = 0
            hour, d = hour_up(hour, d)
        elif (minute & 15) == 9:
            minute = (((minute >> 4) + 1) & 7) << 4
        else:
            minute = (minute & 0x70) | ((minute + 1) & 15)
    elif (sec & 15) == 9:
        sec = (((sec >> 4) + 1) & 7) << 4
    else:
        sec = (sec & 0x70) | ((sec + 1) & 15)
    return sec | (minute << 7) | (hour << 14), d


def date_up(d):
    day = d & 0x3f
    month = (d >> 6) & 0x1f
    year = (d >> 11) & 0xff
    wd = (d >> 19) & 7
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
                year = (year & 0xf0) | ((year + 1) & 15)
        elif (month & 15) == 9:
            month = (month ^ 0x10) & 0x10
        else:
            month = (month & 0x10) | ((month + 1) & 15)
    elif (day & 15) == 9:
        day = (((day >> 4) + 1) & 3) << 4
    else:
        day = (day & 0x30) | ((day + 1) & 15)
    return day | (month << 6) | (year << 11) | (wd << 19)


def hour_up(hour, d):
    if hour == 0x23:
        return 0, date_up(d)
    if (hour & 15) == 9:
        return ((((hour >> 4) + 1) & 3) << 4), d
    return (hour & 0x30) | ((hour + 1) & 15), d


def hour_down(hour):
    if hour == 0:
        return 0
    if (hour & 15) == 0:
        return ((((hour >> 4) - 1) & 3) << 4) | 9
    return (hour & 0x30) | ((hour - 1) & 15)


class Model:
    def __init__(self):
        self.s = {
            "ctrl": 0, "key": 0, "td": 3, "presc": 0x0f07,
            "time": 0, "date": 0x300041,
            "sst": 15, "tst": 0, "dst": 0x300041,
            "trim": 0, "act": 0, "calc": 0, "trimp": 0, "trimn": 0,
            "almt": 0, "alms": 0, "wkup": 0, "adj": 0,
            "tdc": 0, "apc": 7, "ss": 15, "cph": 0,
            "initf": 0, "initn": 0,
            "almwf": 0, "almn": 0, "wkwf": 0, "wkn": 0,
            "tlk": 0, "dlk": 0, "sync": 0,
            "almf": 0, "wkf": 0, "adjp": 0, "hin": 0, "hde": 0,
            "wkd": 0, "wkc": 0, "apre": 0, "spre": 0, "alarm": 0,
        }

    def status(self):
        s = self.s
        return (
            s["almf"] | (s["wkf"] << 1) | (s["sync"] << 2)
            | (s["initf"] << 3) | (s["trimp"] << 4)
            | (s["adjp"] << 5) | (s["hin"] << 6) | (s["hde"] << 7)
            | (s["almwf"] << 8) | (s["wkwf"] << 9)
            | (s["tlk"] << 10) | (s["dlk"] << 11)
            | ((s["key"] == 2) << 12) | ((s["key"] == 1) << 13)
        )

    def read(self, addr):
        s = self.s
        a = addr & 0xffc
        bypass = (s["ctrl"] >> 1) & 1
        values = {
            0x00: s["ctrl"],
            0x04: self.status(),
            0x08: 0,
            0x0c: s["td"],
            0x10: s["presc"],
            0x14: s["time"] if bypass else s["tst"],
            0x18: s["date"] if bypass else s["dst"],
            0x1c: s["ss"] if bypass else s["sst"],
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

    def step(self, sel, enable, write, addr, data):
        o = self.s.copy()
        n = self.s
        a = addr & 0xffc
        we = bool(sel and enable and write)
        re = bool(sel and enable and not write)
        unlocked = o["key"] == 2
        ctrlw = we and a == 0 and unlocked
        init = o["ctrl"] & 1
        byp = (o["ctrl"] >> 1) & 1
        alme = (o["ctrl"] >> 2) & 1
        wken = (o["ctrl"] >> 3) & 1
        tick = o["tdc"] == o["td"]
        ap = o["presc"] & 0x7f
        sp = (o["presc"] >> 8) & 0x7fff

        tdwrite = we and a == 0x0c and unlocked and o["initf"]
        restart = tdwrite or (ctrlw and not (data & 1) and init and o["initf"])
        n["tdc"] = 0 if tick or restart else (o["tdc"] + 1) & 255

        if init != o["initf"]:
            if tick:
                count = o["initn"] + 1
                limit = 2 if init else 4
                if count == limit:
                    n["initf"] = init
                    n["initn"] = 0
                else:
                    n["initn"] = count
        else:
            n["initn"] = 0
        leaving = o["initf"] and not n["initf"]

        wsel = o["act"] & 3
        length = 4096 if wsel == 0 else (2048 if wsel == 1 else 1024)
        if tick:
            n["calc"] = (o["calc"] + 1) % length

        masked = False
        mask = (o["act"] >> 3) & 0x1ff
        for k in range(9):
            if (wsel == 1 and k == 0) or (wsel >= 2 and k < 2):
                continue
            bits = 12 - k
            if (mask & (1 << k)) and (o["calc"] & ((1 << bits) - 1)) == (1 << (bits - 1)):
                masked = True
        inserted = bool((o["act"] & 4) and ap >= 3 and (o["calc"] & 7) == 0)
        pulses = 0
        if tick and not o["initf"]:
            pulses = 1 - int(masked) + int(inserted)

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
            n["ss"] = sp if spre else (o["ss"] - 1) & 0xffff

        trimwrite = we and a == 0x20 and unlocked
        if trimwrite:
            n["trim"] = data & 0xfff
        if o["initf"]:
            n["act"] = n["trim"]
            n["trimp"] = 0
            n["trimn"] = 0
        elif o["trimp"]:
            if apre:
                if o["trimn"] == 2:
                    n["act"] = n["trim"]
                    n["trimp"] = 0
                    n["trimn"] = 0
                else:
                    n["trimn"] = o["trimn"] + 1
        elif trimwrite:
            n["trimp"] = 1
            n["trimn"] = 0

        adjwrite = we and a == 0x38 and unlocked and not o["initf"] and not o["adjp"]
        if adjwrite:
            n["adj"] = data & 0xffff
            n["adjp"] = 1
        if o["initf"]:
            n["adjp"] = 0
            n["hin"] = 0
            n["hde"] = 0
        else:
            if spre:
                n["hin"] = 0
                n["hde"] = 0
            if ctrlw:
                if data & 0x100:
                    n["hin"] = 1
                if data & 0x200:
                    n["hde"] = 1

        time = o["time"]
        date = o["date"]
        if spre:
            time, date = second_step(time, date)
        if apre and o["adjp"] and not o["initf"]:
            n["ss"] = (n["ss"] + (o["adj"] >> 1)) & 0xffff
            if o["adj"] & 1:
                time, date = second_step(time, date)
            n["adjp"] = 0
        if spre:
            hour = (time >> 14) & 0x3f
            if o["hin"] and not o["hde"]:
                hour, date = hour_up(hour, date)
            elif o["hde"] and not o["hin"]:
                hour = hour_down(hour)
            time = (time & 0x3fff) | (hour << 14)
        n["time"] = time
        n["date"] = date

        if leaving:
            n["apc"] = ap
            n["ss"] = sp

        copy = bool(tick and not o["initf"] and o["cph"])
        if o["initf"]:
            n["cph"] = 0
        elif tick:
            n["cph"] = 1 - o["cph"]
        if copy:
            n["sst"] = o["ss"]
            if not o["tlk"] and not (re and a == 0x1c):
                n["tst"] = o["time"]
            if not o["dlk"] and not (re and a in (0x1c, 0x14)):
                n["dst"] = o["date"]
        if re:
            if a == 0x1c:
                n["tlk"] = 1
                n["dlk"] = 1
            elif a == 0x14:
                n["dlk"] = 1
            elif a == 0x18:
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
            n["almn"] = 0
        elif not o["almwf"] and tick:
            if o["almn"] == 1:
                n["almwf"] = 1
                n["almn"] = 0
            else:
                n["almn"] = o["almn"] + 1

        if o["wkwf"] != wken:
            n["wkn"] = 0
        elif tick:
            if o["wkn"] == 1:
                n["wkwf"] = 1 - wken
                n["wkn"] = 0
            else:
                n["wkn"] = o["wkn"] + 1

        selw = (o["wkup"] >> 16) & 7
        reload = (o["wkup"] & 0xffff) + (65536 if selw in (5, 7) else 0)
        expiry = False
        if not wken:
            n["wkd"] = 0
            n["wkc"] = reload
        else:
            if tick:
                n["wkd"] = (o["wkd"] + 1) & 15
            if selw < 4:
                event = tick and (o["wkd"] & ((1 << (selw + 1)) - 1)) == ((1 << (selw + 1)) - 1)
            else:
                event = bool(o["spre"])
            if event:
                if o["wkc"] == 0:
                    expiry = True
                    n["wkc"] = reload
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
        sec = o["time"] & 0x7f
        minute = (o["time"] >> 7) & 0x7f
        hour = (o["time"] >> 14) & 0x3f
        day = o["date"] & 0x3f
        wd = (o["date"] >> 19) & 7
        aday = (almt >> 20) & 0x3f
        daymatch = (wd == (aday & 7)) if (almt & (1 << 26)) else (day == aday)
        submask = (1 << ssm) - 1
        match = (
            ((almt & (1 << 27)) or sec == (almt & 0x7f))
            and ((almt & (1 << 28)) or minute == ((almt >> 7) & 0x7f))
            and ((almt & (1 << 29)) or hour == ((almt >> 14) & 0x3f))
            and ((almt & (1 << 30)) or daymatch)
            and ((o["ss"] & submask) == (alms & submask))
        )
        alarm = bool(sample and match)
        n["alarm"] = int(alarm)
        if we and a == 4 and (data & 1):
            n["almf"] = 0
        if alarm:
            n["almf"] = 1

        if we and a == 8:
            key = data & 0xffff
            if key == 0x3c96:
                if o["key"] != 2:
                    n["key"] = 1
            elif key == 0xb14d:
                if o["key"] == 1:
                    n["key"] = 2
            else:
                n["key"] = 0

        if ctrlw:
            stored = data & 0x37
            if (data & 8) and (wken or o["wkwf"]):
                stored |= 8
            n["ctrl"] = stored
        if tdwrite:
            n["td"] = data & 255
        if we and unlocked and o["initf"]:
            if a == 0x10:
                n["presc"] = data & 0x7fff7f
            elif a == 0x14:
                n["time"] = data & 0xfffff
            elif a == 0x18:
                n["date"] = data & 0x3fffff
        if we and unlocked and (o["initf"] or (not alme and o["almwf"])):
            if a == 0x28:
                n["almt"] = data & 0x7fffffff
            elif a == 0x2c:
                n["alms"] = data & 0xf7fff
        if we and a == 0x30 and unlocked and not wken and o["wkwf"]:
            n["wkup"] = data & 0x7ffff


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.model = Model()
        self.cycles = 0

    async def start(self):
        d = self.dut
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        cocotb.start_soon(Clock(d.PCLK, 10, unit="ns").start())
        await Timer(2, unit="ns")
        await FallingEdge(d.PCLK)
        await RisingEdge(d.PCLK)  # AUDIT FIX: release reset after a rising edge, so the edge before cycle()'s FallingEdge is still in reset
        await Timer(1, unit="ns")
        d.PRESETn.value = 1

    async def cycle(self, addr=0x3c, data=0, sel=0, enable=0, write=0):
        d = self.dut
        await FallingEdge(d.PCLK)
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PADDR.value = addr
        d.PWDATA.value = data
        await Timer(1, unit="ns")
        expected = self.model.read(addr)
        actual = int(d.PRDATA.value)
        assert actual == expected, (
            "pre-edge read cycle %d addr %08x got %08x expected %08x"
            % (self.cycles, addr, actual, expected)
        )
        assert int(d.PREADY.value) == 1

        await RisingEdge(d.PCLK)
        self.model.step(sel, enable, write, addr, data)
        await ReadOnly()
        self.cycles += 1
        s = self.model.s
        actual = int(d.PRDATA.value)
        expected = self.model.read(addr)
        assert actual == expected, (
            "post-edge read cycle %d addr %08x got %08x expected %08x"
            % (self.cycles, addr, actual, expected)
        )
        assert int(d.PREADY.value) == 1
        assert int(d.apre_o.value) == s["apre"], "apre cycle %d" % self.cycles
        assert int(d.spre_o.value) == s["spre"], "spre cycle %d" % self.cycles
        assert int(d.alarm_o.value) == s["alarm"], "alarm cycle %d" % self.cycles
        assert int(d.wkup_o.value) == s["wkf"], "wakeup cycle %d" % self.cycles
        irq = bool((s["almf"] and (s["ctrl"] & 0x10))
                   or (s["wkf"] and (s["ctrl"] & 0x20)))
        assert int(d.IRQ.value) == int(irq), "IRQ cycle %d" % self.cycles

    async def wr(self, addr, data):
        await self.cycle(addr, data, 1, 1, 1)

    async def rd(self, addr):
        await self.cycle(addr, 0, 1, 1, 0)

    async def wait(self, count, addr=0x3c):
        for unused in range(count):
            await self.cycle(addr)

    async def unlock(self):
        await self.wr(8, 0x12343c96)
        await self.wr(8, 0x5678b14d)

    async def enter(self):
        await self.wr(0, 1)
        for unused in range(20):
            if self.model.s["initf"]:
                return
            await self.cycle(4)
        assert False, "initialization entry timed out"

    async def leave(self, ctrl=2):
        await self.wr(0, ctrl & ~1)
        for unused in range(1100):
            if not self.model.s["initf"]:
                return
            await self.cycle(4)
        assert False, "initialization exit timed out"


@cocotb.test()
async def registers_and_keys(dut):
    b = Bench(dut)
    await b.start()
    for addr in range(0, 0x60, 4):
        await b.cycle(addr)
    for addr in (0, 0x0c, 0x10, 0x14, 0x18, 0x20, 0x28, 0x2c, 0x30, 0x38):
        await b.wr(addr, 0xffffffff)
    await b.wr(8, 0xb14d)
    await b.wr(8, 0x3c96)
    await b.wr(8, 0x3c96)
    await b.wr(8, 0x7777)
    await b.wr(8, 0xb14d)
    await b.unlock()
    await b.wr(8, 0x3c96)
    await b.wr(8, 0xb14d)
    await b.enter()
    for addr, value in (
        (0x0c, 0x12340002), (0x10, 0xffffffff),
        (0x14, 0xfedcba98), (0x18, 0x87654321),
        (0x28, 0xffffffff), (0x2c, 0xffffffff),
        (0x20, 0xffffffff), (0x38, 0xffff),
    ):
        await b.wr(addr, value)
    for addr in range(0, 0x40, 4):
        await b.cycle(addr | 0xabc00003)
    await b.leave()
    await b.wr(8, 0)
    await b.wr(0, 0xffffffff)
    await b.wr(0x20, 0)
    for addr in (0, 4, 0x0c, 0x10, 0x20, 0x24, 0x28, 0x2c, 0x38):
        await b.cycle(addr)
    for addr in (0x40, 0x100, 0xffc, 0x12345040):
        await b.wr(addr, 0xffffffff)
        await b.cycle(addr)


@cocotb.test()
async def calendar_shadow_shift(dut):
    b = Bench(dut)
    await b.start()
    await b.unlock()
    cases = [
        (0x23, 0x59, 0x58, 0x31, 0x12, 0x99, 7),
        (0x23, 0x59, 0x59, 0x28, 0x02, 0x00, 6),
        (0x23, 0x59, 0x59, 0x28, 0x02, 0x01, 1),
        (0x23, 0x59, 0x59, 0x29, 0x02, 0x04, 7),
        (0x23, 0x59, 0x59, 0x30, 0x04, 0x20, 3),
        (0x19, 0x59, 0x59, 0x09, 0x09, 0x19, 4),
        (0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 1),
        (0x3f, 0x7f, 0x7f, 0x3f, 0x1f, 0xff, 0),
    ]
    for hour, minute, sec, day, month, year, wd in cases:
        await b.enter()
        await b.wr(0x0c, 0)
        await b.wr(0x10, 0x0201)
        await b.wr(0x14, sec | (minute << 7) | (hour << 14))
        await b.wr(0x18, day | (month << 6) | (year << 11) | (wd << 19))
        await b.leave(2)
        await b.wait(20, 0x14)
        await b.wr(0, 0x102)
        await b.wait(15, 0x14)
        await b.wr(0, 0x202)
        await b.wait(15, 0x14)
        await b.wr(0, 0x302)
        await b.wr(0x38, 0x000b)
        await b.wr(0x38, 0xffff)
        await b.wait(25, 0x1c)
        await b.wr(0, 0)
        await b.rd(0x1c)
        await b.wait(20, 0x14)
        await b.rd(0x14)
        await b.wait(20, 0x18)
        await b.rd(0x18)
        await b.wait(5, 0x14)
        await b.wr(4, 4)
        await b.wait(5, 4)


@cocotb.test()
async def calibration_alarm_wakeup(dut):
    b = Bench(dut)
    await b.start()
    await b.unlock()
    await b.enter()
    await b.wr(0x0c, 0)
    await b.wr(0x10, 0x0303)
    await b.wr(0x20, (0x1ff << 3) | 4 | 2)
    await b.wr(0x28, 0x78000000)
    await b.wr(0x2c, 0x30000)
    await b.leave(2)
    await b.wait(1100, 0x24)
    await b.wr(0x20, (0x155 << 3) | 4 | 1)
    await b.wr(0x20, (0x0aa << 3) | 4 | 3)
    await b.wait(2200, 0x24)
    await b.wr(0x20, (0x1ff << 3) | 4)
    await b.wait(4200, 0x24)

    for ssm in (0, 1, 2, 3, 4, 8, 14, 15):
        await b.wr(0, 2)
        await b.wait(4, 4)
        await b.wr(0x28, 0x78000000)
        await b.wr(0x2c, (ssm << 16) | 2)
        await b.wr(4, 1)
        await b.wr(0, 0x16)
        await b.wait(80, 4)
        await b.wr(4, 1)
        await b.wait(8, 4)

    for sel in range(8):
        await b.wr(0, 2)
        await b.wait(5, 4)
        await b.wr(0x30, (sel << 16) | (sel & 1))
        await b.wait(2, 0x34)
        await b.wr(4, 2)
        await b.wr(0, 0x2a)
        await b.wait(100, 0x34)
        await b.wr(4, 2)
        await b.wait(20, 4)
        await b.wr(0, 2)
        await b.wait(5, 4)


@cocotb.test()
async def randomized_bus_and_modes(dut):
    rng = Random(0x7419)
    b = Bench(dut)
    await b.start()
    await b.unlock()
    await b.enter()
    await b.wr(0x0c, 1)
    await b.wr(0x10, 0x0704)
    await b.leave(2)

    addresses = [0, 4, 8, 0x0c, 0x10, 0x14, 0x18, 0x1c,
                 0x20, 0x24, 0x28, 0x2c, 0x30, 0x34, 0x38, 0x3c, 0x80]
    for i in range(6000):
        choice = rng.randrange(20)
        addr = rng.choice(addresses)
        alias = rng.choice((0, 1, 2, 3, 0x12345000))
        addr |= alias
        if choice < 5:
            await b.rd(addr)
        elif choice < 9:
            await b.wr(addr, rng.getrandbits(32))
        elif choice == 9:
            await b.cycle(addr, rng.getrandbits(32), 1, 0, 1)
        elif choice == 10:
            await b.cycle(addr, rng.getrandbits(32), 0, 1, 1)
        elif choice == 11:
            await b.wr(8, rng.choice((0x3c96, 0xb14d, 0, 0x12343c96)))
        elif choice == 12:
            await b.wr(0, rng.choice((0, 2, 6, 0x16, 0x2a, 0x102, 0x202, 0x302)))
        elif choice == 13:
            await b.wr(4, rng.randrange(8))
        elif choice == 14:
            await b.wr(0x38, rng.randrange(0x10000))
        else:
            await b.cycle(addr)
