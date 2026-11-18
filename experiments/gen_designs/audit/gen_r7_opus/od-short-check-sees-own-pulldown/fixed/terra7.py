import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge
from random import Random


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def step(dut, addr=0x10, sel=0, enable=0, write=0, data=0, wire=None):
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
    return (
        int(dut.PRDATA.value),
        int(dut.ow_oe.value),
        int(dut.ow_o.value),
        int(dut.spu_o.value),
        int(dut.IRQ.value),
    )


async def wr(dut, addr, data):
    await step(dut, addr, 1, 0, 1, data)
    return await step(dut, addr, 1, 1, 1, data)


async def rd(dut, addr):
    result = await step(dut, addr, 1, 0, 0)
    await step(dut, addr, 1, 1, 0)
    return result[0]


async def idle(dut, cycles=1, wire=None):
    result = None
    for _ in range(cycles):
        result = await step(dut, wire=wire)
    return result


async def config(dut, value):
    await wr(dut, 0x04, value | ((value ^ 15) << 4))


async def wait_idle(dut, limit=4000):
    for _ in range(limit):
        status = await rd(dut, 0x10)
        if not (status & 1):
            return status
    assert False, "command did not finish"


def crc_bit(crc, bit):
    feedback = (crc & 1) ^ bit
    return (crc >> 1) ^ (0x8C if feedback else 0)


def crc_byte(crc, value):
    for bit in range(8):
        crc = crc_bit(crc, (value >> bit) & 1)
    return crc


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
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
    assert await rd(dut, 0x1C) == 0
    assert await rd(dut, 0x30) == 0

    await wr(dut, 0x08, 0xA5F01234)
    assert await rd(dut, 0x08) == 0x1234
    await wr(dut, 0x0C, 0xDEADABF6)
    assert await rd(dut, 0x0C) == 0xAB06
    await wr(dut, 0x24, 0x12345678)
    await wr(dut, 0x28, 0x98765432)
    assert await rd(dut, 0x24) == 0x78
    assert await rd(dut, 0x28) == 0x32
    await wr(dut, 0x18, 0xFFFFFABC)
    assert await rd(dut, 0x18) == 0xABC
    await wr(dut, 0x18, 0)

    for value in range(16):
        await config(dut, value)
        assert await rd(dut, 0x04) == value
        await wr(dut, 0x04, value)
        assert await rd(dut, 0x04) == value
        assert (await rd(dut, 0x14)) & 0x80

    await wr(dut, 0x08, 0x4321)
    assert await rd(dut, 0x1234000B) == 0x4321
    await wr(dut, 0xFACE0009, 0xFEDC)
    assert await rd(dut, 0x08) == 0xFEDC
    for address in (0x34, 0x38, 0x3C, 0x40, 0x100, 0x10040):
        await wr(dut, address, 0xFFFFFFFF)
        assert await rd(dut, address) == 0
    assert await rd(dut, 0x08) == 0xFEDC
    await wr(dut, 0x10, 0xFFFFFFFF)
    await wr(dut, 0x2C, 0xFFFFFFFF)
    assert await rd(dut, 0x2C) == 0

    await wr(dut, 0x14, 0xFFF)
    assert (await rd(dut, 0x14)) & 0x800
    await wr(dut, 0x18, 0x80)
    result = await wr(dut, 0x00, 0)
    assert result[4] == 0
    assert (await step(dut))[4] == 1
    result = await wr(dut, 0x14, 0x80)
    assert result[4] == 1
    assert (await step(dut))[4] == 0
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        await wr(dut, 0x00, 0xAB00 | op)
        assert await rd(dut, 0x00) == 0
        assert (await rd(dut, 0x14)) & 0x80
        await wr(dut, 0x14, 0x80)
    await wr(dut, 0x24, 0)
    await wr(dut, 0x00, 6)
    assert await rd(dut, 0x00) == 0
    assert (await rd(dut, 0x14)) & 0x80


@cocotb.test()
async def filter_model(dut):
    await start(dut)
    rng = Random(153)
    for filt in (0, 1, 2, 3, 7, 15):
        await wr(dut, 0x0C, 0xFF00 | filt)
        await idle(dut, 30, wire=1)
        sync1 = 1
        sync2 = 1
        filtered = 1
        count = 0
        level = 1
        remaining = 0
        for _ in range(500):
            if remaining == 0:
                level ^= 1
                remaining = rng.randrange(1, 24)
            remaining -= 1
            old1 = sync1
            old2 = sync2
            sync1 = level
            sync2 = old1
            if old2 == filtered:
                count = 0
            elif count >= filt:
                filtered = old2
                count = 0
            else:
                count += 1
            result = await step(dut, wire=level)
            assert ((result[0] >> 6) & 1) == filtered
            assert result[1:4] == (0, 0, 0)


@cocotb.test()
async def bit_slot_timing_and_pullups(dut):
    await start(dut)
    await wr(dut, 0x0C, 0xFF00)
    cases = (
        (0, 0, 0, 1, 0, 0),
        (0, 0, 1, 0, 0, 0),
        (0, 2, 1, 1, 0, 0),
        (1, 1, 0, 1, 0, 0),
        (1, 0, 1, 1, 1, 0),
        (1, 2, 0, 0, 1, 0),
        (0, 0, 1, 1, 0, 1),
        (1, 1, 1, 1, 1, 1),
    )
    for od, divisor, bit, unused, apu, spu in cases:
        cfg = od | (apu << 2) | (spu << 1)
        await config(dut, cfg)
        await wr(dut, 0x08, divisor | (divisor << 8))
        await wr(dut, 0x14, 0x7FF)
        before = await rd(dut, 0x10)
        old_sbr = (before >> 3) & 1
        await wr(dut, 0x00, 0xA000 | (bit << 8) | 2)
        period = divisor + 1
        release = (4 if od else 6) if bit else (30 if od else 60)
        sample = 8 if od else 15
        end = (36 if od else 70) if bit else (40 if od else 70)
        for cycle in range(1, period * (end + 1) + 1):
            result = await step(dut)
            status = result[0]
            tick = cycle // period - 1
            if tick < 0:
                drive = (0, 0, 0)
            elif tick < release:
                drive = (1, 0, 0)
            elif spu:
                drive = (1, 1, 1)
            elif apu and tick < release + 2:
                drive = (1, 1, 0)
            else:
                drive = (0, 0, 0)
            assert result[1:4] == drive, (od, divisor, bit, cycle)
            assert (status & 1) == (0 if tick >= end else 1)
            expected_sbr = bit if tick >= sample else old_sbr
            assert ((status >> 3) & 1) == expected_sbr
            assert ((status >> 7) & 1) == drive[2]
        flags = await rd(dut, 0x14)
        assert flags & 1
        assert not (flags & (0x08 | 0x40))
        assert await rd(dut, 0x00) == (0xA000 | (bit << 8) | 2)
        if spu:
            assert (await rd(dut, 0x04)) & 2
            await wr(dut, 0x00, 0x0007)
            assert (await rd(dut, 0x10)) & 0x80
            await config(dut, cfg & ~2)
            result = await step(dut)
            assert result[1:4] == (0, 0, 0)
            assert not (result[0] & 0x80)


@cocotb.test()
async def reset_timing_presence_and_short(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0xFF00)
    for od, apu, mode in (
        (0, 0, "none"),
        (0, 1, "presence"),
        (0, 0, "short"),
        (1, 1, "none"),
        (1, 0, "presence"),
        (1, 1, "short"),
    ):
        await idle(dut, 30, wire=1)
        await config(dut, od | (apu << 2) | 2)
        await wr(dut, 0x14, 0x7FF)
        await wr(dut, 0x00, 0x5501)
        g = 10 if od else 0
        h = 280 if od else 480
        si = 3 if od else 8
        pres = 34 if od else 70
        end = g + h + pres + (160 if od else 410)
        check = g + h + si
        sample = g + h + pres
        emode = "short" if od else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
        last = check if emode == "short" else end
        for tick in range(last + 1):
            if mode == "short":
                wire = 0 if tick >= g + h - 8 else 1
            elif mode == "presence":
                wire = 0 if g + h + 12 <= tick < sample + 10 else 1
            else:
                wire = 1
            result = await step(dut, wire=wire)
            status = result[0]
            if g <= tick < g + h:
                drive = (1, 0, 0)
            elif apu and g + h <= tick < g + h + 2:
                drive = (1, 1, 0)
            else:
                drive = (0, 0, 0)
            assert result[1:4] == drive, (od, mode, tick)
            assert (status & 1) == (0 if tick == last else 1)
            assert ((status >> 2) & 1) == (1 if emode == "short" and tick >= check else 0)
            assert ((status >> 1) & 1) == (1 if emode == "presence" and tick >= sample else 0)
        flags = await rd(dut, 0x14)
        assert flags & 1
        assert bool(flags & 2) == (emode == "presence")
        assert bool(flags & 4) == (emode == "short")
        assert not ((await rd(dut, 0x04)) & 2)


@cocotb.test()
async def timeout_abort_and_busy_writes(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x0300)
    await idle(dut, 12, wire=0)
    assert not ((await rd(dut, 0x10)) & 0x40)
    await wr(dut, 0x14, 0x7FF)
    await wr(dut, 0x00, 0x0102)
    for check in range(4):
        result = await step(dut)
        assert result[1:4] == (0, 0, 0)
        if check < 3:
            assert result[0] & 1
            assert result[0] & 0x10000
        else:
            assert not (result[0] & 0x10001)
    assert (await rd(dut, 0x14)) & 0x09 == 0x09

    await idle(dut, 12, wire=1)
    await wr(dut, 0x0C, 0xFF00)
    await wr(dut, 0x24, 0x55)
    await wr(dut, 0x28, 0xA6)
    await wr(dut, 0x1C, 0x31)
    await config(dut, 2)
    await wr(dut, 0x14, 0x7FF)
    await wr(dut, 0x00, 0x0002)
    await step(dut)
    await wr(dut, 0x00, 0x0102)
    await config(dut, 0)
    await wr(dut, 0x24, 0x99)
    assert await rd(dut, 0x00) == 2
    assert await rd(dut, 0x04) == 2
    assert await rd(dut, 0x24) == 0x55
    assert (await rd(dut, 0x14)) & 0x80
    result = await wr(dut, 0x30, 1)
    assert result[1:4] == (0, 0, 0)
    status = await rd(dut, 0x10)
    assert not (status & 1)
    assert ((status >> 8) & 7) == 0
    assert await rd(dut, 0x04) == 0
    assert await rd(dut, 0x28) == 0xA6
    flags = await rd(dut, 0x14)
    assert flags & 0x40
    assert not (flags & 1)


@cocotb.test()
async def triplet_directions(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0xFF00)
    await wr(dut, 0x28, 0x69)
    for ident in (0, 1):
        for comp in (0, 1):
            for requested in (0, 1):
                await idle(dut, 10, wire=1)
                before = await rd(dut, 0x10)
                old_id = (before >> 3) & 1
                old_cmp = (before >> 4) & 1
                old_dir = (before >> 5) & 1
                direction = requested if ident == 0 and comp == 0 else ident
                await wr(dut, 0x00, (requested << 8) | 5)
                for tick in range(211):
                    wire = 1
                    if 10 <= tick < 26 and ident == 0:
                        wire = 0
                    if 80 <= tick < 96 and comp == 0:
                        wire = 0
                    result = await step(dut, wire=wire)
                    status = result[0]
                    assert ((status >> 3) & 1) == (ident if tick >= 15 else old_id)
                    assert ((status >> 4) & 1) == (comp if tick >= 85 else old_cmp)
                    assert ((status >> 5) & 1) == (direction if tick >= 85 else old_dir)
                    if 140 <= tick < 210:
                        release = 6 if direction else 60
                        expected = (1, 0, 0) if tick < 140 + release else (0, 0, 0)
                        assert result[1:4] == expected
                    assert (status & 1) == (0 if tick == 210 else 1)
                assert await rd(dut, 0x28) == 0x69


@cocotb.test()
async def byte_commands_crc_and_fifo(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0xFF00)
    await wr(dut, 0x28, 0x5A)
    crc = 0x5A

    for value in (0x00, 0xFF, 0xA5, 0x3C, 0x81):
        await wr(dut, 0x00, (value << 8) | 3)
        await wait_idle(dut)
        crc = crc_byte(crc, value)
        assert await rd(dut, 0x28) == crc
        assert await rd(dut, 0x2C) == value

    await wr(dut, 0x00, 4)
    await wait_idle(dut)
    crc = crc_byte(crc, 0xFF)
    assert await rd(dut, 0x28) == crc
    assert await rd(dut, 0x2C) == 0xFF

    await wr(dut, 0x14, 0x7FF)
    values = (0x96, 0x00, 0xFF, 0x35)
    for index, value in enumerate(values):
        await wr(dut, 0x1C, value)
        assert ((await rd(dut, 0x10)) >> 8) & 7 == index + 1
    await wr(dut, 0x1C, 0x77)
    assert (await rd(dut, 0x14)) & 0x100
    await wr(dut, 0x24, 4)
    await wr(dut, 0x00, 6)
    await wait_idle(dut)
    for value in values:
        crc = crc_byte(crc, value)
    assert await rd(dut, 0x28) == crc
    assert await rd(dut, 0x24) == 0
    status = await rd(dut, 0x10)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4

    await wr(dut, 0x1C, 0xA7)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x14, 0x7FF)
    await wr(dut, 0x00, 6)
    await wait_idle(dut)
    crc = crc_byte(crc, 0xA7)
    assert await rd(dut, 0x28) == crc
    assert await rd(dut, 0x24) == 1
    assert (await rd(dut, 0x14)) & 0x21 == 0x21

    for index, value in enumerate(values):
        assert await rd(dut, 0x20) == value
        status = await rd(dut, 0x10)
        assert ((status >> 12) & 7) == 3 - index
    await wr(dut, 0x14, 0x200)
    assert await rd(dut, 0x20) == 0
    assert (await rd(dut, 0x14)) & 0x200

    await wr(dut, 0x14, 0x7FF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    await wait_idle(dut)
    assert (await rd(dut, 0x14)) & 0x11 == 0x11
    assert await rd(dut, 0x24) == 1


@cocotb.test()
async def block_stalls_and_flush(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0xFF00)
    await config(dut, 8)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    await idle(dut, 10)
    status = await rd(dut, 0x10)
    assert status & 1
    assert status & 0x20000
    await wr(dut, 0x1C, 0xA5)
    await wait_idle(dut)
    assert await rd(dut, 0x24) == 0
    assert await rd(dut, 0x20) == 0xA5

    for value in (0x11, 0x22, 0x33, 0x44):
        await wr(dut, 0x1C, value)
    await wr(dut, 0x24, 4)
    await wr(dut, 0x00, 6)
    await wait_idle(dut)
    assert ((await rd(dut, 0x10)) >> 12) & 7 == 4

    await wr(dut, 0x1C, 0x5A)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    for _ in range(1000):
        status = await rd(dut, 0x10)
        if status & 0x20000:
            break
    else:
        assert False, "RX-full stall did not occur"
    assert status & 1
    assert await rd(dut, 0x24) == 1
    assert await rd(dut, 0x20) == 0x11
    await wait_idle(dut)
    assert await rd(dut, 0x24) == 0
    for value in (0x22, 0x33, 0x44, 0x5A):
        assert await rd(dut, 0x20) == value

    await wr(dut, 0x1C, 0x12)
    await wr(dut, 0x1C, 0x34)
    await wr(dut, 0x30, 6)
    status = await rd(dut, 0x10)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 0
    assert await rd(dut, 0x30) == 0
