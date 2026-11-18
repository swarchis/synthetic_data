import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly


async def init(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    for _ in range(3):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.ow_oe.value) == 0
    assert int(dut.ow_o.value) == 0
    assert int(dut.spu_o.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def edge(dut, addr=0, sel=0, enable=0, write=0, data=0, wire=None):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PWDATA.value = data
    if wire is not None:
        dut.ow_i.value = wire
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def wr(dut, addr, data):
    await edge(dut, addr, 1, 0, 1, data)
    return await edge(dut, addr, 1, 1, 1, data)


async def rd(dut, addr):
    return await edge(dut, addr)


async def pop(dut):
    await edge(dut, 0x20, 1, 0, 0)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x20
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return value


async def cfg(dut, value):
    await wr(dut, 0x04, value | ((value ^ 15) << 4))


def drive(dut):
    return (int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.spu_o.value))


def crc_bit(crc, bit):
    feedback = (crc ^ bit) & 1
    return (crc >> 1) ^ (0x8C if feedback else 0)


async def wait_idle(dut, limit=5000):
    for _ in range(limit):
        status = await rd(dut, 0x10)
        if not (status & 1):
            return status
    assert False, "command did not finish"


@cocotb.test()
async def registers_and_interrupts(dut):
    await init(dut)
    assert await rd(dut, 0x00) == 0
    assert await rd(dut, 0x04) == 0
    assert await rd(dut, 0x08) == 0x1863
    assert await rd(dut, 0x0C) == 0x4003
    assert await rd(dut, 0x10) == 0x40
    assert await rd(dut, 0x18) == 0
    assert await rd(dut, 0x20) == 0
    assert await rd(dut, 0x24) == 0
    assert await rd(dut, 0x28) == 0
    assert await rd(dut, 0x2C) == 0
    assert await rd(dut, 0x30) == 0
    assert await rd(dut, 0x14) & 0x800

    for value in range(16):
        await cfg(dut, value)
        assert await rd(dut, 0x04) == value
    await wr(dut, 0x04, 0x00)
    assert await rd(dut, 0x04) == 15
    assert await rd(dut, 0x14) & 0x80

    await wr(dut, 0x08, 0xABCD1234)
    assert await rd(dut, 0x08) == 0x1234
    await wr(dut, 0x0C, 0xFFFFA5FB)
    assert await rd(dut, 0x0C) == 0xA50B
    await wr(dut, 0x24, 0x123456A7)
    assert await rd(dut, 0x24) == 0xA7
    await wr(dut, 0x28, 0x1234565A)
    assert await rd(dut, 0x28) == 0x5A
    assert await rd(dut, 0xABCD000B) == 0x1234
    assert await rd(dut, 0x48) == 0
    assert await rd(dut, 0x34) == 0
    await wr(dut, 0x10048, 0)
    assert await rd(dut, 0x08) == 0x1234
    await wr(dut, 0x10, 0xFFFFFFFF)
    await wr(dut, 0x2C, 0xFFFFFFFF)
    assert await rd(dut, 0x2C) == 0

    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x18, 0xFFFF0080)
    assert await rd(dut, 0x18) == 0x80
    await wr(dut, 0x00, 0xA507)
    assert int(dut.IRQ.value) == 0
    flags = await rd(dut, 0x14)
    assert flags & 0x80
    assert int(dut.IRQ.value) == 1
    assert await rd(dut, 0x00) == 0
    await wr(dut, 0x14, 0x80)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0
    assert not (await rd(dut, 0x14) & 0x80)

    await wr(dut, 0x24, 0)
    for op in (0, 6, 7, 8, 15):
        await wr(dut, 0x00, 0xFF00 | op)
        assert await rd(dut, 0x00) == 0
        assert await rd(dut, 0x14) & 0x80
        await wr(dut, 0x14, 0x80)

    await wr(dut, 0x08, 0x0505)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 0)
    await wr(dut, 0x24, 0x55)
    await wr(dut, 0x00, 0xABF2)
    assert await rd(dut, 0x00) == 0xAB02
    await wr(dut, 0x00, 0x1203)
    await cfg(dut, 1)
    await wr(dut, 0x24, 0x99)
    assert await rd(dut, 0x00) == 0xAB02
    assert await rd(dut, 0x04) == 0
    assert await rd(dut, 0x24) == 0x55
    assert await rd(dut, 0x14) & 0x80
    await wr(dut, 0x30, 1)
    assert not (await rd(dut, 0x10) & 1)
    assert await rd(dut, 0x14) & 0x40


@cocotb.test()
async def input_filter(dut):
    await init(dut)
    for filt in (0, 1, 3, 7, 15):
        await wr(dut, 0x0C, 0x4000 | filt)
        for _ in range(24):
            await edge(dut, 0x10, wire=1)
        first = 1
        second = 1
        filtered = 1
        count = 0
        pattern = []
        for length in (1, filt + 1, 2, filt + 2, 4, 20, 1, 19):
            pattern.extend([0] * length)
            pattern.extend([1] * (filt + 5))
        for level in pattern:
            old_first = first
            old_second = second
            first = level
            second = old_first
            if old_second == filtered:
                count = 0
            elif count >= filt:
                filtered = old_second
                count = 0
            else:
                count += 1
            status = await edge(dut, 0x10, wire=level)
            assert ((status >> 6) & 1) == filtered, (filt, level, count)


@cocotb.test()
async def bit_slot_timing_and_pullups(dut):
    await init(dut)
    await wr(dut, 0x0C, 0x4000)
    for od, divisor, bit, apu, spu in (
        (0, 0, 1, 0, 0),
        (0, 0, 0, 1, 0),
        (1, 0, 1, 1, 0),
        (1, 2, 0, 1, 0),
        (0, 1, 1, 0, 1),
        (1, 0, 0, 1, 1),
    ):
        await wr(dut, 0x08, divisor | (divisor << 8))
        await cfg(dut, od | (apu << 2) | (spu << 1))
        await wr(dut, 0x14, 0xFFF)
        await wr(dut, 0x00, (bit << 8) | 2)
        assert drive(dut) == (0, 0, 0)
        period = divisor + 1
        release = (4 if od else 6) if bit else (30 if od else 60)
        sample = 8 if od else 15
        end = (36 if od else 70) if bit else (40 if od else 70)
        for cycle in range(1, period * (end + 1) + 1):
            status = await edge(dut, 0x10)
            if cycle < period:
                expected = (0, 0, 0)
            else:
                tick = (cycle - period) // period
                if tick < release:
                    expected = (1, 0, 0)
                elif spu:
                    expected = (1, 1, 1)
                elif apu and tick < release + 2:
                    expected = (1, 1, 0)
                else:
                    expected = (0, 0, 0)
            assert drive(dut) == expected, (od, divisor, bit, cycle, expected, drive(dut))
            if cycle == period * (sample + 1):
                assert ((status >> 3) & 1) == bit
            if cycle < period * (end + 1):
                assert status & 1
            else:
                assert not (status & 1)
                assert bool(status & 0x80) == bool(spu)
        flags = await rd(dut, 0x14)
        assert flags & 1
        if spu:
            assert await rd(dut, 0x04) & 2
            await cfg(dut, od | (apu << 2))
            assert drive(dut) == (0, 0, 0)
            assert not (await rd(dut, 0x04) & 2)
        for _ in range(5):
            await edge(dut)


async def exercise_byte(dut, op, data, samples, initial_crc, initial_rdata):
    await wr(dut, 0x28, initial_crc)
    await wr(dut, 0x00, (data << 8) | op)
    status = await edge(dut, 0x10, wire=1)
    assert status & 1
    assert drive(dut) == (1, 0, 0)
    crc = initial_crc
    rdata = initial_rdata
    for slot in range(8):
        sent = (data >> slot) & 1
        release = 6 if op == 4 or sent else 60
        for tick in range(1, 71):
            external = 0 if samples[slot] == 0 and (op == 4 or sent) and 2 <= tick <= 19 else 1
            addr = 0x2C if tick == 15 else (0x28 if tick == 16 else 0x10)
            value = await edge(dut, addr, wire=external)
            if tick == 15:
                rdata = (rdata >> 1) | (samples[slot] << 7)
                assert value == rdata, (op, slot, value, rdata)
                crc = crc_bit(crc, sent if op == 3 else samples[slot])
            if tick == 16:
                assert value == crc, (op, slot, value, crc)
            if tick < release:
                expected = (1, 0, 0)
            elif tick == 70 and slot != 7:
                expected = (1, 0, 0)
            else:
                expected = (0, 0, 0)
            assert drive(dut) == expected, (op, slot, tick, drive(dut))
    assert not (await rd(dut, 0x10) & 1)
    assert await rd(dut, 0x2C) == rdata
    assert await rd(dut, 0x28) == crc
    return rdata


@cocotb.test()
async def byte_commands_and_crc(dut):
    await init(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 0)
    samples = [1, 0, 1, 1, 0, 0, 1, 0]
    rdata = await exercise_byte(dut, 4, 0xD5, samples, 0xA7, 0)
    data = 0xA5
    samples = [0, 0, 1, 0, 0, 1, 0, 1]
    await exercise_byte(dut, 3, data, samples, 0x39, rdata)


@cocotb.test()
async def reset_timing_and_detection(dut):
    await init(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    for od, apu, mode in ((0, 0, 0), (0, 1, 1), (1, 1, 0), (1, 0, 2)):
        await cfg(dut, od | (apu << 2))
        await wr(dut, 0x14, 0xFFF)
        await wr(dut, 0x00, 1)
        g = 10 if od else 0
        h = 280 if od else 480
        short_tick = g + h + (3 if od else 8)
        presence_tick = g + h + (34 if od else 70)
        end_tick = g + h + (34 + 160 if od else 70 + 410)
        emode = 2 if od else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
        if emode == 2:
            end_tick = short_tick
        for tick in range(end_tick + 1):
            if mode == 1:
                external = 0 if g + h + 15 <= tick <= presence_tick + 5 else 1
            elif mode == 2:
                external = 0 if g + h - 5 <= tick <= short_tick else 1
            else:
                external = 1
            status = await edge(dut, 0x10, wire=external)
            if g <= tick < g + h:
                expected = (1, 0, 0)
            elif apu and g + h <= tick < g + h + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert drive(dut) == expected, (od, mode, tick)
            if tick < end_tick:
                assert status & 1
            else:
                assert not (status & 1)
            if tick == short_tick:
                assert bool(status & 4) == (emode == 2)
            if tick == presence_tick:
                assert bool(status & 2) == (emode == 1)
        flags = await rd(dut, 0x14)
        assert flags & 1
        assert bool(flags & 2) == (emode == 1)
        assert bool(flags & 4) == (emode == 2)
        for _ in range(8):
            await edge(dut, wire=1)


@cocotb.test()
async def recovery_timeout_and_abort(dut):
    await init(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x0300)
    for _ in range(5):
        await edge(dut, 0x10, wire=0)
    assert not (await rd(dut, 0x10) & 0x40)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x00, 0x0102)
    for check in range(4):
        status = await edge(dut, 0x10, wire=0)
        assert drive(dut) == (0, 0, 0)
        if check < 3:
            assert status & 1
            assert status & 0x10000
        else:
            assert not (status & 1)
            assert not (status & 0x10000)
    flags = await rd(dut, 0x14)
    assert flags & 0x09 == 0x09

    await wr(dut, 0x0C, 0x0000)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x00, 0x0102)
    status = await edge(dut, 0x10, wire=0)
    assert not (status & 1)
    assert not (status & 0x10000)
    assert await rd(dut, 0x14) & 0x09 == 0x09

    for _ in range(6):
        await edge(dut, wire=1)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 6)
    await wr(dut, 0x1C, 0x55)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x00, 0x0002)
    await edge(dut)
    assert drive(dut) == (1, 0, 0)
    await wr(dut, 0x30, 1)
    assert drive(dut) == (0, 0, 0)
    status = await rd(dut, 0x10)
    assert not (status & 1)
    assert not (status & 0x700)
    assert await rd(dut, 0x04) == 4
    flags = await rd(dut, 0x14)
    assert flags & 0x40
    assert not (flags & 1)


@cocotb.test()
async def fifo_and_block(dut):
    await init(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 0)
    await wr(dut, 0x14, 0xFFF)
    for byte in (0xFF, 0x00, 0xA5, 0x3C):
        await wr(dut, 0x1C, byte)
    assert ((await rd(dut, 0x10) >> 8) & 7) == 4
    assert await rd(dut, 0x1C) == 0
    await wr(dut, 0x1C, 0x77)
    assert await rd(dut, 0x14) & 0x100

    await wr(dut, 0x24, 4)
    await wr(dut, 0x28, 0)
    await wr(dut, 0x00, 6)
    await wait_idle(dut, 3000)
    status = await rd(dut, 0x10)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    assert await rd(dut, 0x24) == 0
    assert await rd(dut, 0x2C) == 0x3C
    crc = 0
    for byte in (0xFF, 0x00, 0xA5, 0x3C):
        for bit in range(8):
            crc = crc_bit(crc, (byte >> bit) & 1)
    assert await rd(dut, 0x28) == crc

    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x1C, 0xFF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    await wait_idle(dut, 1000)
    assert await rd(dut, 0x24) == 1
    assert await rd(dut, 0x14) & 0x21 == 0x21
    assert ((await rd(dut, 0x10) >> 12) & 7) == 4

    for byte in (0xFF, 0x00, 0xA5, 0x3C):
        assert await rd(dut, 0x20) == byte
        assert await pop(dut) == byte
    assert await rd(dut, 0x20) == 0
    await wr(dut, 0x14, 0x200)
    assert await pop(dut) == 0
    assert await rd(dut, 0x14) & 0x200

    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    await wait_idle(dut, 20)
    assert await rd(dut, 0x14) & 0x11 == 0x11

    await cfg(dut, 8)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    for _ in range(5):
        status = await rd(dut, 0x10)
    assert status & 1
    assert status & 0x20000
    assert drive(dut) == (0, 0, 0)
    await wr(dut, 0x1C, 0x69)
    await wait_idle(dut, 1000)
    assert await rd(dut, 0x24) == 0
    assert await pop(dut) == 0x69
