import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


CMD = 0x00
STATUS = 0x04
CFG = 0x08
IFLAG = 0x0C
IEN = 0x10
DIVSTD = 0x14
DIVOD = 0x18
FILT = 0x1C
TMO = 0x20
BLEN = 0x24
FCTRL = 0x28
TXDATA = 0x2C
RXDATA = 0x30
RSR = 0x34
CRC = 0x38
ID = 0x3C


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def start(self):
        d = self.dut
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.ow_i.value = 1
        cocotb.start_soon(Clock(d.PCLK, 10, unit="ns").start())
        for _ in range(3):
            await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        d.PRESETn.value = 1

    async def tick(self, addr=STATUS, write=None, read=False, wire=None,
                   sel=None, enable=None):
        d = self.dut
        await FallingEdge(d.PCLK)
        d.PADDR.value = addr
        if wire is not None:
            d.ow_i.value = wire
        if sel is None:
            sel = 1 if write is not None or read else 0
        if enable is None:
            enable = 1 if write is not None or read else 0
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = 1 if write is not None else 0
        if write is not None:
            d.PWDATA.value = write
        await RisingEdge(d.PCLK)
        await ReadOnly()
        assert int(d.PREADY.value) == 1
        return (
            int(d.PRDATA.value),
            int(d.ow_oe.value),
            int(d.ow_o.value),
            int(d.spu_o.value),
            int(d.IRQ.value),
        )

    async def write(self, addr, value):
        return await self.tick(addr, write=value)

    async def peek(self, addr):
        return (await self.tick(addr))[0]

    async def flags(self):
        return await self.peek(IFLAG)

    async def clear_flags(self):
        await self.write(IFLAG, 0x1FFF)
        await self.tick()

    async def cfg(self, value):
        return await self.write(CFG, value | ((value ^ 15) << 4))

    async def command(self, op, arg=0):
        return await self.write(CMD, (arg << 8) | op)

    async def idle_until_done(self, limit=5000):
        for _ in range(limit):
            s = (await self.tick())[0]
            if not (s & 1):
                return s
        assert False, "command did not finish"


def crc_byte(crc, value):
    for i in range(8):
        m = (crc & 1) ^ ((value >> i) & 1)
        crc = (crc >> 1) ^ (0x8C if m else 0)
    return crc


@cocotb.test()
async def registers_and_interrupts(dut):
    b = Bench(dut)
    await b.start()

    defaults = {
        CMD: 0, STATUS: 0x10, CFG: 0, IFLAG: 0, IEN: 0,
        DIVSTD: 3, DIVOD: 0, FILT: 0, TMO: 255, BLEN: 0,
        FCTRL: 0, TXDATA: 0, RXDATA: 0, RSR: 0, CRC: 0,
        ID: 0x4F574D31,
    }
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr]

    for addr, mask in [
        (IEN, 0x1FFF), (DIVSTD, 0xFF), (DIVOD, 0xFF),
        (FILT, 0xF), (TMO, 0xFF), (BLEN, 0x1F),
    ]:
        await b.write(addr, 0xFFFFA5D3)
        assert await b.peek(addr) == (0xA5D3 & mask)
        await b.write(addr, 0)
        assert await b.peek(addr) == 0

    await b.write(FCTRL, 0xFFCF)
    assert await b.peek(FCTRL) == 0x47
    await b.write(FCTRL, 0)

    for addr in [STATUS, RXDATA, RSR, ID, 0x40, 0x7C, 0xFC]:
        before = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == before

    assert await b.peek(0x1234003F) == 0x4F574D31
    await b.write(0xABCD0017, 0x12345678)
    assert await b.peek(DIVSTD) == 0x78
    assert await b.peek(0xFFFFFF40) == 0

    await b.tick(DIVSTD, write=0x55, sel=0, enable=1)
    await b.tick(DIVSTD, write=0x66, sel=1, enable=0)
    assert await b.peek(DIVSTD) == 0x78

    for v in range(16):
        await b.cfg(v)
        assert await b.peek(CFG) == v
        # Avoid keeping FOW or SPU armed while testing the next value.
        await b.cfg(0)
    await b.clear_flags()
    await b.write(CFG, 0x00)
    assert await b.peek(CFG) == 0
    assert (await b.flags()) & (1 << 6)

    await b.clear_flags()
    await b.write(IEN, 1 << 6)
    r = await b.write(CFG, 0x00)
    assert r[4] == 0
    r = await b.tick(IFLAG)
    assert r[0] & (1 << 6)
    assert r[4] == 1
    r = await b.write(IFLAG, 1 << 6)
    assert not (r[0] & (1 << 6))
    assert r[4] == 1
    assert (await b.tick())[4] == 0

    await b.clear_flags()
    for op in [0, 7, 8, 9, 11, 12, 13, 14, 15]:
        await b.command(op, 0xA5)
        await b.tick()
        assert (await b.flags()) & (1 << 5)
        assert await b.peek(CMD) == 0
        await b.clear_flags()
    await b.command(6, 0xFF)
    await b.tick()
    assert (await b.flags()) & (1 << 5)
    assert await b.peek(CMD) == 0

    await b.command(10, 0xBC)
    assert await b.peek(CMD) == 0xBC0A


@cocotb.test()
async def input_filter_and_timeout(dut):
    b = Bench(dut)
    await b.start()
    for length in [0, 1, 3, 15]:
        await b.write(FILT, length)
        for _ in range(20):
            await b.tick(wire=1)
        for i in range(1, length + 5):
            s = (await b.tick(wire=0))[0]
            assert ((s >> 4) & 1) == (1 if i < length + 3 else 0)
        for i in range(1, length + 5):
            s = (await b.tick(wire=1))[0]
            assert ((s >> 4) & 1) == (0 if i < length + 3 else 1)

    await b.write(FILT, 0)
    await b.write(DIVSTD, 0)
    await b.write(TMO, 3)
    for _ in range(5):
        await b.tick(wire=0)
    await b.clear_flags()
    r = await b.command(2, 1)
    # Command write selected CMD; inspect pins, then status on subsequent edges.
    assert r[1:3] == (0, 1)
    for i in range(1, 5):
        s = (await b.tick())[0]
        if i < 4:
            assert (s & 3) == 3
        else:
            assert (s & 3) == 0
    f = await b.flags()
    assert f & (1 << 3)
    assert not (f & 1)
    assert await b.peek(RSR) == 0

    # A rising filtered wire takes priority over a timeout.
    await b.write(TMO, 20)
    r = await b.command(2, 1)
    assert r[1:3] == (0, 1)
    for _ in range(3):
        await b.tick(wire=1)
    r = await b.tick()
    assert (r[0] & 3) == 1
    assert r[1:3] == (1, 0)
    await b.command(10)
    await b.tick()
    assert (await b.flags()) & (1 << 4)


async def run_slots(b, speed, op, arg, kinds, samples, rsr, crc):
    # With divisor zero, each following rising edge is a tick end.
    if speed:
        a, e = 4, 4
        lengths = {"w0": (30, 40), "w1": (4, 34), "rd": (4, 36)}
    else:
        a, e = 6, 9
        lengths = {"w0": (60, 70), "w1": (6, 70), "rd": (6, 70)}

    r = await b.command(op, arg)
    assert r[1:3] == (1, 0)
    for slot, kind in enumerate(kinds):
        low, total = lengths[kind]
        sample = samples[slot]
        for t in range(1, total + 1):
            # A low external device is used only for requested read samples.
            wire = 0 if kind == "rd" and sample == 0 and t <= a + e else 1
            r = await b.tick(wire=wire)
            s, oe, out = r[0], r[1], r[2]
            if t < low:
                assert (oe, out) == (1, 0)
            elif t < total:
                assert (oe, out) == (0, 1)
            elif slot + 1 < len(kinds):
                assert (oe, out) == (1, 0)
            else:
                assert (oe, out) == (0, 1)
            expected_busy = not (slot == len(kinds) - 1 and t == total)
            assert bool(s & 1) == expected_busy
            expected_bitn = (slot + (1 if t == total else 0)) & 7
            assert ((s >> 20) & 7) == expected_bitn
            if t == a + e:
                rsr = (rsr >> 1) | (sample << 7)
                if op in (3, 4, 6):
                    m = (crc & 1) ^ sample
                    crc = (crc >> 1) ^ (0x8C if m else 0)
                if op == 2:
                    assert ((s >> 7) & 1) == sample
    assert await b.peek(RSR) == rsr
    assert await b.peek(CRC) == crc
    return rsr, crc


@cocotb.test()
async def slot_timing_bytes_and_crc(dut):
    b = Bench(dut)
    await b.start()
    await b.write(DIVSTD, 0)
    await b.write(DIVOD, 0)
    rsr = 0
    crc = 0
    for speed in [0, 1]:
        await b.cfg(speed)
        for bit in [0, 1]:
            kind = "rd" if bit else "w0"
            rsr, crc = await run_slots(b, speed, 2, bit, [kind], [bit], rsr, crc)

        for byte in [0x00, 0xFF, 0x96, 0x3A]:
            kinds = ["w1" if (byte >> i) & 1 else "w0" for i in range(8)]
            samples = [(byte >> i) & 1 for i in range(8)]
            rsr, crc = await run_slots(b, speed, 3, byte, kinds, samples, rsr, crc)

        byte = 0xA6 if speed == 0 else 0x59
        samples = [(byte >> i) & 1 for i in range(8)]
        rsr, crc = await run_slots(b, speed, 4, 0xF0, ["rd"] * 8, samples, rsr, crc)
        assert await b.peek(RXDATA) == byte
        await b.tick(RXDATA, read=True)
        assert await b.peek(RXDATA) == 0

    await b.write(CRC, 0xFFFFFFFF)
    assert await b.peek(CRC) == 0


@cocotb.test()
async def triplet_search(dut):
    b = Bench(dut)
    await b.start()
    await b.write(DIVOD, 0)
    await b.cfg(1)
    rsr = 0
    for first, second, arg in [
        (0, 0, 0), (0, 0, 1), (0, 1, 1),
        (1, 0, 0), (1, 1, 0),
    ]:
        direction = 1 if first else (0 if second else arg)
        kinds = ["rd", "rd", "w1" if direction else "w0"]
        samples = [first, second, direction]
        rsr, _ = await run_slots(b, 1, 5, arg, kinds, samples, rsr, 0)
        s = await b.peek(STATUS)
        assert ((s >> 7) & 1) == first
        assert ((s >> 8) & 1) == second
        assert ((s >> 9) & 1) == direction


@cocotb.test()
async def resets_presence_and_short(dut):
    b = Bench(dut)
    await b.start()
    await b.write(DIVSTD, 0)
    await b.write(DIVOD, 1)  # AUDIT FIX B: DIVOD=1, see od-d0-own-release-seen-at-short-sample
    for speed in [0, 1]:
        await b.cfg(speed)
        if speed:
            start, release, short, presence, end = 10, 290, 293, 324, 484
        else:
            start, release, short, presence, end = 0, 480, 488, 550, 960

        for mode in ["none", "presence", "short"]:
            await b.clear_flags()
            for _ in range(5):
                await b.tick(wire=1)
            r = await b.command(1, 0x73)
            assert r[1:3] == ((1, 0) if start == 0 else (0, 1))
            last = short if mode == "short" else end
            for t in range(1, last + 1):
                if mode == "short":
                    wire = 0 if t >= release - 5 else 1
                elif mode == "presence":
                    wire = 0 if short + 1 <= t <= presence else 1  # AUDIT FIX A: presence pulse after the short sample (was release + 5)
                else:
                    wire = 1
                if speed:
                    await b.tick(wire=wire)  # AUDIT FIX B: extra edge per tick
                r = await b.tick(wire=wire)
                s, oe, out = r[0], r[1], r[2]
                if start <= t < release:
                    assert (oe, out) == (1, 0)
                else:
                    assert (oe, out) == (0, 1)
                assert bool(s & 1) == (t < last)
                if t == short:
                    assert ((s >> 6) & 1) == (mode == "short")
                    if mode == "short":
                        assert not (s & (1 << 5))
                if mode != "short" and t == presence:
                    assert ((s >> 5) & 1) == (mode == "presence")
            await b.tick(wire=1)
            f = await b.flags()
            assert f & 1
            assert bool(f & (1 << 1)) == (mode == "presence")
            assert bool(f & (1 << 2)) == (mode == "short")
            assert ((await b.peek(STATUS)) >> 20) & 7 == 0


@cocotb.test()
async def fifo_block_and_flags(dut):
    b = Bench(dut)
    await b.start()
    await b.write(DIVOD, 0)
    await b.cfg(1)
    values = [0x00, 0xFF, 0x96, 0x39]
    for i, value in enumerate(values):
        await b.write(TXDATA, value)
        s = await b.peek(STATUS)
        assert ((s >> 12) & 7) == i + 1
    await b.write(TXDATA, 0xE7)
    assert (await b.flags()) & (1 << 7)
    assert ((await b.peek(STATUS)) >> 12) & 7 == 4

    await b.write(BLEN, 4)
    await b.command(6, 0)
    s = await b.peek(STATUS)
    assert s & 1
    assert ((s >> 12) & 7) == 3
    await b.idle_until_done(2000)
    assert await b.peek(BLEN) == 0
    s = await b.peek(STATUS)
    assert ((s >> 12) & 7) == 0
    assert ((s >> 16) & 7) == 4
    crc = 0
    for value in values:
        crc = crc_byte(crc, value)
    assert await b.peek(CRC) == crc
    for i, value in enumerate(values):
        assert await b.peek(RXDATA) == value
        await b.tick(RXDATA, read=True)
        s = await b.peek(STATUS)
        assert ((s >> 16) & 7) == 3 - i
    assert await b.peek(RXDATA) == 0
    await b.clear_flags()
    await b.tick(RXDATA, read=True)
    assert (await b.flags()) & (1 << 9)

    # A block can wait indefinitely for TX data and resumes after a push.
    await b.clear_flags()
    await b.write(BLEN, 1)
    await b.command(6, 2)
    s = await b.peek(STATUS)
    assert (s & 5) == 5
    assert (await b.flags()) & (1 << 12)
    for _ in range(20):
        assert ((await b.tick())[0] & 5) == 5
    await b.write(TXDATA, 0xA5)
    s = (await b.tick())[0]
    assert (s & 5) == 1
    await b.idle_until_done(500)
    assert ((await b.peek(STATUS)) >> 16) & 7 == 0

    await b.write(TXDATA, 0x12)
    await b.write(TXDATA, 0x34)
    await b.write(FCTRL, 0x100 | 0x25)
    assert await b.peek(FCTRL) == 0x25
    assert ((await b.peek(STATUS)) >> 12) & 7 == 0
    await b.tick()
    assert (await b.flags()) & (1 << 10)
    # Set wins over a simultaneous W1C while the threshold remains true.
    await b.write(IFLAG, 1 << 10)
    assert (await b.flags()) & (1 << 10)
    await b.write(FCTRL, 0)
    await b.clear_flags()
    assert not ((await b.flags()) & (1 << 10))


@cocotb.test()
async def abort_strong_pullup_and_force(dut):
    b = Bench(dut)
    await b.start()
    await b.write(DIVOD, 0)
    await b.cfg(1 | 4)
    await b.command(2, 1)
    await b.idle_until_done(100)
    s = await b.peek(STATUS)
    assert s & (1 << 3)
    assert int(dut.spu_o.value) == 1
    assert (int(dut.ow_oe.value), int(dut.ow_o.value)) == (0, 1)
    assert await b.peek(CFG) == 5

    await b.command(4)
    assert (await b.peek(CFG)) == 1
    assert not ((await b.peek(STATUS)) & (1 << 3))
    await b.command(10, 0x52)
    await b.tick()
    assert await b.peek(CMD) == 0x520A
    assert (await b.flags()) & (1 << 4)

    await b.cfg(8)
    r = await b.tick()
    assert r[1:3] == (1, 0)
    # The forced-low wire has propagated into the filter.
    for _ in range(5):
        await b.tick()
    await b.write(TMO, 20)
    r = await b.command(2, 1)
    assert r[1:3] == (0, 1)
    assert (await b.peek(STATUS)) & 2
    await b.command(10)
    r = await b.tick()
    assert not (r[0] & 3)
    assert r[1:3] == (1, 0)
    await b.cfg(0)
    r = await b.tick()
    assert r[1:3] == (0, 1)
