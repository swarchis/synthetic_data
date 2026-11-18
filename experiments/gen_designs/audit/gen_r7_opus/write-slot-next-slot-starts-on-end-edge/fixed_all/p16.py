import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly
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
    for _ in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def step(dut, addr=0, sel=0, enable=0, write=0, data=0, wire=1):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PWDATA.value = data
    dut.ow_i.value = wire
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def wr(dut, addr, data, wire=1):
    await step(dut, addr, 1, 0, 1, data, wire)
    return await step(dut, addr, 1, 1, 1, data, wire)


async def rd(dut, addr, wire=1):
    value = await step(dut, addr, 1, 0, 0, 0, wire)
    await step(dut, addr, 1, 1, 0, 0, wire)
    return value


async def cfg(dut, value):
    await wr(dut, 0x04, value | ((value ^ 15) << 4))


def crc_bit(crc, bit):
    feedback = (crc & 1) ^ bit
    return (crc >> 1) ^ (0x8C if feedback else 0)


async def wait_idle(dut, limit=10000):
    for _ in range(limit):
        status = await step(dut, 0x10)
        if not (status & 1):
            return status
    assert False, "command did not finish"


@cocotb.test()
async def registers_fifo_and_interrupts(dut):
    await start(dut)

    expected = {
        0x00: 0, 0x04: 0, 0x08: 0x1863, 0x0C: 0x4003,
        0x10: 0x40, 0x18: 0, 0x1C: 0, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0,
    }
    for addr in expected:
        assert await step(dut, addr) == expected[addr]

    assert (await step(dut, 0x14)) == 0x800
    for addr in (0x34, 0x38, 0x3C, 0x40, 0x100, 0xFFFF):
        assert await step(dut, addr) == 0

    await wr(dut, 0x1234000B, 0xDEADBEEF)
    assert await step(dut, 0x08) == 0xBEEF
    assert await step(dut, 0xABCD0009) == 0xBEEF
    await wr(dut, 0x0C, 0x1234ABF7)
    assert await step(dut, 0x0C) == 0xAB07
    await wr(dut, 0x24, 0xABCDEF35)
    await wr(dut, 0x28, 0xFFFFFFA6)
    await wr(dut, 0x18, 0xFFFFF123)
    assert await step(dut, 0x24) == 0x35
    assert await step(dut, 0x28) == 0xA6
    assert await step(dut, 0x18) == 0x123

    await wr(dut, 0x04, 0xF0)
    assert await step(dut, 0x04) == 0
    await wr(dut, 0x04, 0x1234565A)
    assert await step(dut, 0x04) == 0xA
    await wr(dut, 0x04, 0xAA)
    assert await step(dut, 0x04) == 0xA
    assert (await step(dut, 0x14)) & 0x80

    await wr(dut, 0x14, 0x80)
    assert not ((await step(dut, 0x14)) & 0x80)
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        await wr(dut, 0x00, 0xABF0 | op)
        assert await step(dut, 0x00) == 0
        assert (await step(dut, 0x14)) & 0x80
        await wr(dut, 0x14, 0x80)
    await wr(dut, 0x24, 0)
    await wr(dut, 0x00, 6)
    assert await step(dut, 0x00) == 0
    assert (await step(dut, 0x14)) & 0x80

    await wr(dut, 0x14, 0xFFF)
    assert (await step(dut, 0x14)) == 0x800
    await wr(dut, 0x18, 0x100)
    assert int(dut.IRQ.value) == 0
    for byte in (0x11, 0x22, 0x33, 0x44):
        await wr(dut, 0x1C, byte)
    assert ((await step(dut, 0x10)) >> 8) & 7 == 4
    await wr(dut, 0x1C, 0x55)
    assert (await step(dut, 0x14)) & 0x100
    assert int(dut.IRQ.value) == 1
    await wr(dut, 0x14, 0x100)
    await step(dut)
    assert int(dut.IRQ.value) == 0
    await wr(dut, 0x30, 2)
    assert ((await step(dut, 0x10)) >> 8) & 7 == 0

    await wr(dut, 0x14, 0x200)
    assert await rd(dut, 0x20) == 0
    assert (await step(dut, 0x14)) & 0x200
    await wr(dut, 0x30, 7)
    assert await step(dut, 0x30) == 0


@cocotb.test()
async def filter_model(dut):
    await start(dut)
    rng = Random(8241)
    sync1 = 1
    sync2 = 1
    filtered = 1
    count = 0
    filt = 3
    wire = 1

    for i in range(1300):
        if i % 37 == 0:
            wire ^= 1
        elif rng.randrange(14) == 0:
            wire ^= 1

        changing = i % 71 == 20
        new_filt = rng.randrange(16)
        if changing:
            addr = 0x0C
            sel = 1
            enable = 1
            write = 1
            data = 0x4000 | new_filt
        else:
            addr = 0x10
            sel = 0
            enable = 0
            write = 0
            data = 0

        if sync2 == filtered:
            next_count = 0
            next_filtered = filtered
        elif count >= filt:
            next_count = 0
            next_filtered = sync2
        else:
            next_count = count + 1
            next_filtered = filtered

        value = await step(dut, addr, sel, enable, write, data, wire)
        sync1, sync2 = wire, sync1
        filtered, count = next_filtered, next_count
        if changing:
            filt = new_filt
        else:
            assert ((value >> 6) & 1) == filtered, "filter mismatch at cycle %d" % i


@cocotb.test()
async def write_slot_timing_crc_and_pullups(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)

    for od, data, seed, strong in (
        (0, 0xA5, 0x39, 0),
        (1, 0x69, 0xC7, 1),
        (0, 0x00, 0xFF, 1),
        (1, 0xFF, 0x00, 0),
    ):
        settings = od | 4 | (2 if strong else 0)
        await cfg(dut, settings)
        await wr(dut, 0x28, seed)
        await wr(dut, 0x00, (data << 8) | 3)
        assert await step(dut, 0x00) == ((data << 8) | 3)

        # The preceding observation is the command start edge, tick 0.
        assert int(dut.ow_oe.value) == 1
        assert int(dut.ow_o.value) == 0
        assert int(dut.spu_o.value) == 0

        crc = seed
        rdata = 0
        # RDATA is not cleared by command start.
        # The previous command has completed eight shifts.
        if od == 1 and data == 0x69:
            rdata = 0xA5
        elif od == 0 and data == 0x00:
            rdata = 0x69
        elif od == 1 and data == 0xFF:
            rdata = 0x00

        slot = 0
        tick = 0
        while slot < 8:
            bit = (data >> slot) & 1
            release = (4 if od else 6) if bit else (30 if od else 60)
            sample = 8 if od else 15
            end = ((34 if bit else 40) if od else 70)

            if tick == sample:
                crc = crc_bit(crc, bit)
                rdata = (rdata >> 1) | (bit << 7)

            if tick < release:
                drive = (1, 0, 0)
            elif strong and slot == 7:
                drive = (1, 1, 1)
            elif tick < release + 2:
                drive = (1, 1, 0)
            else:
                drive = (0, 0, 0)

            if tick == end:
                if slot == 7:
                    drive = (1, 1, 1) if strong else (0, 0, 0)
                else:
                    drive = (1, 0, 0)

            assert (int(dut.ow_oe.value), int(dut.ow_o.value),
                    int(dut.spu_o.value)) == drive, (
                        "drive mismatch slot %d tick %d" % (slot, tick))

            if tick == end:
                slot += 1
                tick = 1  # FIX: the end edge of a slot is check 0 / start edge (tick 0) of the next slot when the line is 1 (spec 279, 305-312); the next edge is its tick 1
            else:
                tick += 1

            if slot < 8:
                address = 0x28 if (tick & 1) else 0x2C
                value = await step(dut, address)
                if address == 0x28:
                    expected = crc
                    if tick == sample:
                        expected = crc_bit(crc, (data >> slot) & 1)
                else:
                    expected = rdata
                    if tick == sample:
                        expected = (rdata >> 1) | (((data >> slot) & 1) << 7)
                assert value == expected

        status = await step(dut, 0x10)
        assert not (status & 1)
        assert ((status >> 7) & 1) == strong
        assert await step(dut, 0x28) == crc
        assert await step(dut, 0x2C) == data
        assert (await step(dut, 0x14)) & 1

        if strong:
            # A rejected command cannot disarm an active strong pullup.
            await wr(dut, 0x00, 0xF)
            assert int(dut.spu_o.value) == 1
            assert (await step(dut, 0x04)) & 2
            await cfg(dut, od | 4)
            assert int(dut.spu_o.value) == 0
            assert int(dut.ow_oe.value) == 0


@cocotb.test()
async def recovery_timeout_abort_and_busy_writes(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x0300)
    for _ in range(6):
        status = await step(dut, 0x10, wire=0)
    assert not (status & 0x40)

    await wr(dut, 0x00, 0x0102, wire=0)
    for check in range(4):
        status = await step(dut, 0x10, wire=0)
        assert int(dut.ow_oe.value) == 0
        if check < 3:
            assert status & 1
            assert status & 0x10000
        else:
            assert not (status & 1)
            assert not (status & 0x10000)
    flags = await step(dut, 0x14, wire=0)
    assert (flags & 0x9) == 0x9

    await wr(dut, 0x14, 0xFFF, wire=0)
    await wr(dut, 0x0C, 0x0000, wire=0)
    await wr(dut, 0x00, 0x0002, wire=0)
    status = await step(dut, 0x10, wire=0)
    assert not (status & 1)
    assert not (status & 0x10000)
    assert (await step(dut, 0x14, wire=0)) & 8

    for _ in range(6):
        await step(dut, wire=1)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 2)
    await wr(dut, 0x24, 0x55)
    await wr(dut, 0x1C, 0xAB)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x00, 0x0002)
    await wr(dut, 0x00, 0x0102)
    await wr(dut, 0x04, 0xF0)
    await wr(dut, 0x24, 0x99)
    assert await step(dut, 0x24) == 0x55
    assert await step(dut, 0x00) == 0x0002
    assert await step(dut, 0x04) == 2
    assert (await step(dut, 0x14)) & 0x80
    await wr(dut, 0x30, 1)
    status = await step(dut, 0x10)
    assert not (status & 1)
    assert ((status >> 8) & 7) == 0
    assert int(dut.ow_oe.value) == 0
    assert int(dut.spu_o.value) == 0
    assert await step(dut, 0x04) == 0
    flags = await step(dut, 0x14)
    assert flags & 0x40
    assert not (flags & 1)


@cocotb.test()
async def reset_timing_presence_and_short(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)

    for od, mode in ((0, 0), (0, 1), (0, 2), (1, 1), (1, 2)):
        await cfg(dut, od | 4 | 2)
        await wr(dut, 0x14, 0xFFF)
        await wr(dut, 0x00, 0xAB01)
        assert await step(dut, 0x04) == (od | 4)

        # The CFG observation above is reset tick 0.
        g = 10 if od else 0
        h = 280 if od else 480
        si = 3 if od else 8
        presence = 34 if od else 70
        end = g + h + presence + (160 if od else 410)
        short_tick = g + h + si
        sample_tick = g + h + presence
        emode = 2 if od else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
        last = short_tick if emode == 2 else end

        for tick in range(last + 1):
            if tick:
                wire = 1
                if mode == 2 and tick >= g + h:
                    wire = 0
                if mode == 1 and g + h + si + 3 <= tick < sample_tick + 5:
                    wire = 0
                status = await step(dut, 0x10, wire=wire)
            else:
                # Tick 0 was already observed through CFG.
                status = None

            if g <= tick < g + h:
                drive = (1, 0, 0)
            elif g + h <= tick < g + h + 2:
                drive = (1, 1, 0)
            else:
                drive = (0, 0, 0)
            assert (int(dut.ow_oe.value), int(dut.ow_o.value),
                    int(dut.spu_o.value)) == drive

            if status is not None:
                if tick < last:
                    assert status & 1
                else:
                    assert not (status & 1)
                if tick >= short_tick:
                    assert ((status >> 2) & 1) == (1 if emode == 2 else 0)
                if emode != 2 and tick >= sample_tick:
                    assert ((status >> 1) & 1) == (1 if emode == 1 else 0)

        flags = await step(dut, 0x14)
        assert flags & 1
        assert bool(flags & 2) == (emode == 1)
        assert bool(flags & 4) == (emode == 2)
        for _ in range(8):
            await step(dut)


@cocotb.test()
async def block_fifo_crc_and_stalls(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 0)
    await wr(dut, 0x28, 0x5A)
    data = (0xA5, 0x00, 0xFF, 0x3C)
    for byte in data:
        await wr(dut, 0x1C, byte)
    await wr(dut, 0x24, 4)
    await wr(dut, 0x00, 6)
    await wait_idle(dut, 4000)
    await step(dut)
    status = await step(dut, 0x10)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    assert await step(dut, 0x24) == 0
    assert await step(dut, 0x2C) == data[-1]

    crc = 0x5A
    for byte in data:
        for bit in range(8):
            crc = crc_bit(crc, (byte >> bit) & 1)
    assert await step(dut, 0x28) == crc

    # A fifth block byte cannot be stored while RX is full.
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x1C, 0x96)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    await wait_idle(dut, 1000)
    flags = await step(dut, 0x14)
    assert (flags & 0x21) == 0x21
    assert await step(dut, 0x24) == 1
    assert ((await step(dut, 0x10)) >> 12) & 7 == 4

    for byte in data:
        assert await rd(dut, 0x20) == byte
    assert await step(dut, 0x20) == 0
    assert ((await step(dut, 0x10)) >> 12) & 7 == 0

    # Empty TX with STALL clear terminates; with STALL set it waits.
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    await wait_idle(dut, 10)
    assert (await step(dut, 0x14)) & 0x10

    await cfg(dut, 8)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    for _ in range(10):
        status = await step(dut, 0x10)
        assert status & 1
        assert status & 0x20000
        assert int(dut.ow_oe.value) == 0
    await wr(dut, 0x1C, 0xD2)
    await wait_idle(dut, 1000)
    assert await rd(dut, 0x20) == 0xD2
    assert await step(dut, 0x24) == 0
