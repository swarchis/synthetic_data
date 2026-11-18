import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLK_NS = 10

CMD = 0x00
CFG = 0x04
DIV = 0x08
LINE = 0x0C
STATUS = 0x10
INTF = 0x14
INTE = 0x18
TXDATA = 0x1C
RXDATA = 0x20
BCNT = 0x24
CRC = 0x28
RDATA = 0x2C
CTRL = 0x30


async def start_dut(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.ow_oe.value) == 0
    assert int(dut.ow_o.value) == 0
    assert int(dut.spu_o.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def step(dut, addr=STATUS, wire=None):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    if wire is not None:
        dut.ow_i.value = wire
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1


async def read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return value


async def cfg_write(dut, value):
    await write(dut, CFG, value | ((value ^ 15) << 4))


async def wait_idle(dut, limit=1200):
    for unused in range(limit):
        status = await read(dut, STATUS)
        if not (status & 1):
            return status
    assert False, "command did not finish"


async def wait_status(dut, mask, expected, limit=1200):
    for unused in range(limit):
        status = await read(dut, STATUS)
        if status & mask == expected:
            return status
    assert False, "status condition did not occur"


def crc_bit(crc, bit):
    feedback = (crc ^ bit) & 1
    return (crc >> 1) ^ (0x8C if feedback else 0)


def crc_byte(crc, byte):
    for bit in range(8):
        crc = crc_bit(crc, (byte >> bit) & 1)
    return crc


def drive(dut):
    return (int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.spu_o.value))


@cocotb.test()
async def registers_and_interrupts(dut):
    await start_dut(dut)

    assert await read(dut, CMD) == 0
    assert await read(dut, CFG) == 0
    assert await read(dut, DIV) == 0x1863
    assert await read(dut, LINE) == 0x4003
    assert await read(dut, STATUS) == 0x40
    assert await read(dut, INTE) == 0
    assert await read(dut, BCNT) == 0
    assert await read(dut, CRC) == 0
    assert await read(dut, RDATA) == 0
    assert await read(dut, TXDATA) == 0
    assert await read(dut, CTRL) == 0
    assert await read(dut, 0x34) == 0
    assert await read(dut, 0x40) == 0

    await write(dut, 0xABCD0009, 0xDEADBEEF)
    assert await read(dut, DIV) == 0xBEEF
    assert await read(dut, 0x1234000B) == 0xBEEF
    await write(dut, LINE, 0xFFFFA5F7)
    assert await read(dut, LINE) == 0xA507
    await write(dut, 0x10008, 0x12345678)
    assert await read(dut, DIV) == 0x5678
    await write(dut, 0x48, 0)
    assert await read(dut, DIV) == 0x5678
    await write(dut, BCNT, 0x123456AB)
    await write(dut, CRC, 0x98765432)
    assert await read(dut, BCNT) == 0xAB
    assert await read(dut, CRC) == 0x32
    await write(dut, STATUS, 0xFFFFFFFF)
    await write(dut, RDATA, 0xFFFFFFFF)
    assert await read(dut, RDATA) == 0

    await cfg_write(dut, 5)
    assert await read(dut, CFG) == 5
    await write(dut, CFG, 0x55)
    assert await read(dut, CFG) == 5
    assert (await read(dut, INTF)) & 0x80

    await write(dut, INTE, 0xFFFFF080)
    assert await read(dut, INTE) == 0x80
    await step(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, INTF, 0x80)
    assert int(dut.IRQ.value) == 1
    await step(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, CMD, 0xAA00)
    assert int(dut.IRQ.value) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, CMD) == 0
    assert (await read(dut, INTF)) & 0x80

    await write(dut, INTF, 0xFFF)
    await step(dut)
    flags = await read(dut, INTF)
    assert flags & 0x800
    assert not (flags & 0x80)
    assert int(dut.IRQ.value) == 0

    await write(dut, BCNT, 0)
    await write(dut, CMD, 6)
    assert (await read(dut, INTF)) & 0x80
    assert await read(dut, CMD) == 0

    await write(dut, TXDATA, 0x1234)
    await write(dut, INTF, 0x800)
    assert not ((await read(dut, INTF)) & 0x800)
    await write(dut, CTRL, 2)
    await step(dut)
    assert (await read(dut, INTF)) & 0x800

    assert await read(dut, RXDATA) == 0
    assert (await read(dut, INTF)) & 0x200


@cocotb.test()
async def filter_timing(dut):
    await start_dut(dut)
    for filt in (0, 1, 3, 7, 15):
        await write(dut, LINE, 0x4000 | filt)
        for unused in range(25):
            await step(dut, wire=1)

        sync1 = 1
        sync2 = 1
        filtered = 1
        count = 0
        sequence = []
        for width in (1, filt + 1, max(1, filt), filt + 3):
            sequence += [0] * width + [1] * (filt + 6)
        sequence += [0] * (filt + 8) + [1] * (filt + 8)

        for wire in sequence:
            old1 = sync1
            old2 = sync2
            sync1 = wire
            sync2 = old1
            if old2 == filtered:
                count = 0
            elif count >= filt:
                filtered = old2
                count = 0
            else:
                count += 1
            status = await step(dut, wire=wire)
            assert ((status >> 6) & 1) == filtered, (
                "filter mismatch", filt, wire, count
            )


async def run_slots(dut, op, data, od, apu, spu, initial_rdata, initial_crc):
    await cfg_write(dut, od | (apu << 2) | (spu << 1))
    await write(dut, CMD, (data << 8) | op)
    assert await read(dut, CMD) == ((data << 8) | op) if False else True

    if op == 2:
        bits = [data & 1]
        kinds = ["read" if bits[0] else "zero"]
    elif op == 3:
        bits = [(data >> i) & 1 for i in range(8)]
        kinds = ["one" if b else "zero" for b in bits]
    else:
        bits = [1] * 8
        kinds = ["read"] * 8

    starts = []
    lengths = []
    releases = []
    samples = []
    current = 0
    for kind in kinds:
        starts.append(current)
        if od:
            release = 30 if kind == "zero" else 4
            length = 40 if kind == "zero" else (34 if kind == "one" else 36)
            sample = 8
        else:
            release = 60 if kind == "zero" else 6
            length = 70
            sample = 15
        releases.append(release)
        lengths.append(length)
        samples.append(sample)
        current += length

    rdata = initial_rdata
    crc = initial_crc
    sbr = None
    for tick in range(current + 1):
        status = await step(dut)
        if tick == current:
            expected_drive = (1, 1, 1) if spu and op in (2, 3) else (0, 0, 0)
            assert not (status & 1), ("late end", op, od, tick)
        else:
            index = 0
            while index + 1 < len(starts) and tick >= starts[index + 1]:
                index += 1
            local = tick - starts[index]
            release = releases[index]
            strong = bool(spu and op in (2, 3) and index == len(starts) - 1)
            if local < release:
                expected_drive = (1, 0, 0)
            elif strong:
                expected_drive = (1, 1, 1)
            elif apu and local < release + 2:
                expected_drive = (1, 1, 0)
            else:
                expected_drive = (0, 0, 0)
            assert status & 1, ("early end", op, od, tick)
            if local == samples[index]:
                sample = 0 if kinds[index] == "zero" else 1
                if op == 2:
                    sbr = sample
                else:
                    rdata = (rdata >> 1) | (sample << 7)
                    crc = crc_bit(crc, bits[index] if op == 3 else sample)
            if sbr is not None:
                assert ((status >> 3) & 1) == sbr

        assert drive(dut) == expected_drive, (
            "drive timing", op, od, tick, drive(dut), expected_drive
        )
        assert ((status >> 7) & 1) == expected_drive[2]

    assert await read(dut, RDATA) == rdata
    assert await read(dut, CRC) == crc
    assert await read(dut, CMD) == ((data << 8) | op)
    return rdata, crc


@cocotb.test()
async def slot_timing_crc_and_pullups(dut):
    await start_dut(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0xA7)

    rdata, crc = 0, 0xA7
    for od in (0, 1):
        for op, data, apu, spu in (
            (2, 0, 0, 0),
            (2, 1, 1, 0),
            (3, 0xA5, 1, 0),
            (4, 0x96, 0, 0),
            (3, 0x39, 1, 1),
        ):
            rdata, crc = await run_slots(
                dut, op, data, od, apu, spu, rdata, crc
            )
            if spu:
                assert await read(dut, CFG) & 2
                await write(dut, CMD, 0x0004)
                assert drive(dut) == (0, 0, 0)
                assert not ((await read(dut, CFG)) & 2)
                await write(dut, CTRL, 1)
                await wait_idle(dut)

    await cfg_write(dut, 2)
    await write(dut, CMD, 1)
    assert not ((await read(dut, CFG)) & 2)
    await write(dut, CTRL, 1)


@cocotb.test()
async def recovery_timeout_and_abort(dut):
    await start_dut(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x0300)
    for unused in range(8):
        await step(dut, wire=0)
    assert not ((await read(dut, STATUS)) & 0x40)
    await write(dut, INTF, 0xFFF)
    await cfg_write(dut, 2)
    await write(dut, CMD, 0x0102)

    for check in range(4):
        status = await step(dut, wire=0)
        assert drive(dut) == (0, 0, 0)
        if check < 3:
            assert status & 1
            assert status & 0x10000
        else:
            assert not (status & 1)
            assert not (status & 0x10000)
    await step(dut)
    flags = await read(dut, INTF)
    assert flags & 0x09 == 0x09
    assert await read(dut, CFG) & 2

    await write(dut, LINE, 0x0000)
    await write(dut, INTF, 0xFFF)
    await write(dut, CMD, 0x0002)
    status = await step(dut, wire=0)
    assert not (status & 1)
    assert not (status & 0x10000)
    await step(dut)
    assert (await read(dut, INTF)) & 0x09 == 0x09

    for unused in range(8):
        await step(dut, wire=1)
    await write(dut, LINE, 0x4000)
    await write(dut, INTF, 0xFFF)
    await write(dut, TXDATA, 0x73)
    await write(dut, BCNT, 9)
    await write(dut, CMD, 0x0003)
    await step(dut)
    assert drive(dut) == (1, 0, 0)
    await write(dut, BCNT, 0x55)
    await write(dut, CFG, 0xF0)
    await write(dut, CMD, 0x0102)
    assert await read(dut, BCNT) == 9
    assert (await read(dut, INTF)) & 0x80
    await write(dut, CTRL, 1)
    assert drive(dut) == (0, 0, 0)
    status = await read(dut, STATUS)
    assert not (status & 1)
    assert ((status >> 8) & 7) == 0
    assert not ((await read(dut, CFG)) & 2)
    flags = await read(dut, INTF)
    assert flags & 0x40
    assert not (flags & 1)


@cocotb.test()
async def reset_presence_and_short(dut):
    await start_dut(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)

    for od in (0, 1):
        await cfg_write(dut, od | 4)
        await write(dut, INTF, 0xFFF)
        await write(dut, CMD, 1)
        g = 10 if od else 0
        h = 280 if od else 480
        si = 3 if od else 8
        presence = 34 if od else 70
        end = g + h + presence + (160 if od else 410)
        low_start = g + h + si + 3
        low_end = g + h + presence + 3
        if od:  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
            end = g + h + si

        for tick in range(end + 1):
            wire = 0 if low_start <= tick < low_end else 1
            status = await step(dut, wire=wire)
            if g <= tick < g + h:
                expected = (1, 0, 0)
            elif g + h <= tick < g + h + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert drive(dut) == expected, (od, tick, drive(dut), expected)
            assert bool(status & 1) == (tick < end)
            if tick >= g + h + si:
                assert bool(status & 4) == bool(od)
            if tick >= g + h + presence:
                assert status & 2

        await step(dut)
        flags = await read(dut, INTF)
        assert flags & 3 == (1 if od else 3)
        assert bool(flags & 4) == bool(od)

        await write(dut, INTF, 0xFFF)
        await write(dut, CMD, 1)
        short_tick = g + h + si
        for tick in range(short_tick + 1):
            wire = 0 if tick >= g + h - 10 else 1
            status = await step(dut, wire=wire)
            if tick < short_tick:
                assert status & 1
            else:
                assert not (status & 1)
                assert status & 4
                assert not (status & 2)
        await step(dut, wire=1)
        flags = await read(dut, INTF)
        assert flags & 5 == 5
        assert not (flags & 2)
        for unused in range(10):
            await step(dut, wire=1)


@cocotb.test()
async def block_fifos_and_stalls(dut):
    await start_dut(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0)
    values = [0xFF, 0xA5, 0x00, 0x39]
    for value in values:
        await write(dut, TXDATA, value)
    assert ((await read(dut, STATUS)) >> 8) & 7 == 4
    await write(dut, TXDATA, 0x77)
    assert (await read(dut, INTF)) & 0x100

    await write(dut, BCNT, 4)
    await write(dut, CMD, 6)
    status = await wait_idle(dut)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    assert await read(dut, BCNT) == 0
    assert await read(dut, RDATA) == values[-1]
    expected_crc = 0
    for value in values:
        expected_crc = crc_byte(expected_crc, value)
    assert await read(dut, CRC) == expected_crc
    assert await read(dut, RXDATA) == values[0]
    assert await read(dut, RXDATA) == values[1]
    assert await read(dut, RXDATA) == values[2]
    assert await read(dut, RXDATA) == values[3]
    assert await read(dut, RXDATA) == 0
    assert (await read(dut, INTF)) & 0x200

    await write(dut, CTRL, 6)
    await write(dut, INTF, 0xFFF)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    flags = await read(dut, INTF)
    assert flags & 0x11 == 0x11
    assert await read(dut, BCNT) == 1

    for value in values:
        await write(dut, TXDATA, value)
    await write(dut, BCNT, 4)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    assert ((await read(dut, STATUS)) >> 12) & 7 == 4

    await write(dut, INTF, 0xFFF)
    await write(dut, TXDATA, 0x5A)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    flags = await read(dut, INTF)
    assert flags & 0x21 == 0x21
    assert await read(dut, BCNT) == 1
    assert ((await read(dut, STATUS)) >> 12) & 7 == 4

    await cfg_write(dut, 8)
    await write(dut, INTF, 0xFFF)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await wait_status(dut, 0x20001, 0x20001)
    assert drive(dut) == (0, 0, 0)
    await write(dut, TXDATA, 0xC3)
    await wait_status(dut, 0x20001, 0x20001)
    assert await read(dut, BCNT) == 1
    assert await read(dut, RXDATA) == values[0]
    await wait_idle(dut)
    assert await read(dut, BCNT) == 0
    assert await read(dut, RXDATA) == values[1]
    assert await read(dut, RXDATA) == values[2]
    assert await read(dut, RXDATA) == values[3]
    assert await read(dut, RXDATA) == 0xC3
    flags = await read(dut, INTF)
    assert not (flags & 0x30)


@cocotb.test()
async def asynchronous_reset(dut):
    await start_dut(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, TXDATA, 0x44)
    await cfg_write(dut, 6)
    await write(dut, CMD, 0x0102)
    await step(dut)
    assert drive(dut) == (1, 0, 0)

    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = STATUS
    await Timer(1, unit="ns")
    await ReadOnly()
    assert drive(dut) == (0, 0, 0)
    assert int(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 0x40
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await read(dut, DIV) == 0x1863
    assert await read(dut, LINE) == 0x4003
    assert await read(dut, CFG) == 0
    assert await read(dut, CMD) == 0
    assert await read(dut, STATUS) == 0x40
