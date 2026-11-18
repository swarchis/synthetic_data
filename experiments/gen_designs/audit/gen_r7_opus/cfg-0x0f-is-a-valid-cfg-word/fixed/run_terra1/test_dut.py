import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge


async def start(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def cycle(dut, addr=0x10, sel=0, enable=0, write=0, data=0, wire=None):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PADDR.value = addr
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
    await cycle(dut, addr, 1, 0, 1, data)
    return await cycle(dut, addr, 1, 1, 1, data)


async def rd(dut, addr):
    result = await cycle(dut, addr, 1, 0, 0)
    await cycle(dut, addr, 1, 1, 0)
    return result[0]


async def peek(dut, addr):
    return (await cycle(dut, addr))[0]


async def cfg(dut, value):
    await wr(dut, 0x04, value | ((value ^ 15) << 4))


async def idle_cycles(dut, count, wire=None):
    result = None
    for unused in range(count):
        result = await cycle(dut, wire=wire)
    return result


async def wait_done(dut, limit=5000):
    for unused in range(limit):
        result = await cycle(dut)
        if not (result[0] & 1):
            return result
    assert False, "command did not finish"


def crc_byte(crc, byte):
    for bit in range(8):
        feedback = (crc ^ (byte >> bit)) & 1
        crc = (crc >> 1) ^ (0x8C if feedback else 0)
    return crc


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    assert await peek(dut, 0x00) == 0
    assert await peek(dut, 0x04) == 0
    assert await peek(dut, 0x08) == 0x1863
    assert await peek(dut, 0x0C) == 0x4003
    assert await peek(dut, 0x10) == 0x40
    assert await peek(dut, 0x18) == 0
    assert await peek(dut, 0x20) == 0
    assert await peek(dut, 0x24) == 0
    assert await peek(dut, 0x28) == 0
    assert await peek(dut, 0x2C) == 0
    assert await peek(dut, 0x30) == 0
    assert await peek(dut, 0x14) & 0x800

    await wr(dut, 0x10008, 0xA5B6C7D8)
    assert await peek(dut, 0x0B) == 0xC7D8
    await wr(dut, 0x0C, 0xFEDCBAFF)
    assert await peek(dut, 0x0C) == 0xBA0F
    await wr(dut, 0x24, 0x123456AB)
    await wr(dut, 0x28, 0x123456CD)
    assert await peek(dut, 0x24) == 0xAB
    assert await peek(dut, 0x28) == 0xCD
    await wr(dut, 0x18, 0xFFFFF080)
    assert await peek(dut, 0x18) == 0x080

    for value in range(16):
        await cfg(dut, value)
        assert await peek(dut, 0x04) == value
        await wr(dut, 0x04, value)
        assert await peek(dut, 0x04) == value
        assert bool(await peek(dut, 0x14) & 0x80) == (value != 15)  # FIX(cfg-0x0f): 0x0F has PWDATA[7:4]=0x0 = ~0xF, a valid complement-checked word (spec 100-101), so it is accepted
        await wr(dut, 0x14, 0x80)

    await cfg(dut, 0)
    await wr(dut, 0x14, 0xFFF)
    await idle_cycles(dut, 2)
    assert (await peek(dut, 0x14) & 0xFFF) == 0x800
    assert int(dut.IRQ.value) == 0

    await cycle(dut, 0x00, 1, 0, 1, 0xAA07)
    result = await cycle(dut, 0x00, 1, 1, 1, 0xAA07)
    assert result[4] == 0
    result = await cycle(dut, 0x14)
    assert result[0] & 0x80
    assert result[4] == 1
    result = await wr(dut, 0x14, 0x80)
    assert result[4] == 1
    result = await cycle(dut, 0x14)
    assert not (result[0] & 0x80)
    assert result[4] == 0

    for op in [0, 7, 8, 9, 10, 11, 12, 13, 14, 15]:
        await wr(dut, 0x00, (0x55 << 8) | op)
        assert await peek(dut, 0x00) == 0
        assert await peek(dut, 0x14) & 0x80
        await wr(dut, 0x14, 0x80)

    await wr(dut, 0x24, 0)
    await wr(dut, 0x00, 6)
    assert await peek(dut, 0x00) == 0
    assert await peek(dut, 0x14) & 0x80

    for addr in [0x34, 0x38, 0x3C, 0x40, 0x104, 0xFFFF]:
        await wr(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0
    for addr in [0x10, 0x20, 0x2C]:
        await wr(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, 0x24) == 0
    assert await peek(dut, 0x28) == 0xCD
    assert await peek(dut, 0x2C) == 0


@cocotb.test()
async def filter_timing(dut):
    await start(dut)
    for filt in [0, 1, 3, 7, 15]:
        await wr(dut, 0x0C, 0x4000 | filt)
        await idle_cycles(dut, 25, wire=1)
        sync1 = 1
        sync2 = 1
        filtered = 1
        count = 0
        pattern = (
            [(0, 1), (1, 3), (0, filt + 1), (1, 25),
             (0, filt + 8), (1, filt + 8), (0, 2), (1, 25)]
        )
        for level, length in pattern:
            for unused in range(length):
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
                result = await cycle(dut, wire=level)
                assert ((result[0] >> 6) & 1) == filtered


@cocotb.test()
async def bit_timing_pullups_and_abort(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 4)
    await wr(dut, 0x00, 0x0102)
    result = await cycle(dut)
    assert result[0] & 1
    assert result[1:4] == (1, 0, 0)
    for tick in range(1, 71):
        result = await cycle(dut)
        if tick < 6:
            assert result[1:4] == (1, 0, 0)
        elif tick < 8:
            assert result[1:4] == (1, 1, 0)
        else:
            assert result[1:4] == (0, 0, 0)
        assert bool(result[0] & 1) == (tick < 70)
        if tick >= 15:
            assert result[0] & 8
    result = await cycle(dut, 0x14)
    assert result[0] & 1

    await cfg(dut, 2)
    await wr(dut, 0x00, 0x0002)
    result = await cycle(dut)
    assert result[1:4] == (1, 0, 0)
    for tick in range(1, 71):
        result = await cycle(dut)
        if tick < 60:
            assert result[1:4] == (1, 0, 0)
        else:
            assert result[1:4] == (1, 1, 1)
        if tick >= 15:
            assert not (result[0] & 8)
        assert bool(result[0] & 1) == (tick < 70)
    assert await peek(dut, 0x04) == 2
    assert (await peek(dut, 0x10) & 0x80) != 0

    await wr(dut, 0x00, 0x0007)
    assert int(dut.spu_o.value) == 1
    assert await peek(dut, 0x04) == 2
    await wr(dut, 0x00, 0x0004)
    assert int(dut.spu_o.value) == 0
    assert await peek(dut, 0x04) == 0
    await wr(dut, 0x30, 1)
    assert int(dut.ow_oe.value) == 0
    assert not (await peek(dut, 0x10) & 1)
    assert await peek(dut, 0x14) & 0x40


@cocotb.test()
async def write_and_read_bytes(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 0)
    seed = 0x5A
    await wr(dut, 0x28, seed)

    for byte in [0x00, 0xFF, 0xA5, 0x3C, 0x81]:
        await wr(dut, 0x00, (byte << 8) | 3)
        assert (await cycle(dut))[1:4] == (1, 0, 0)
        for bit in range(8):
            release = 6 if ((byte >> bit) & 1) else 60
            for tick in range(1, 71):
                result = await cycle(dut)
                if tick < release:
                    assert result[1:4] == (1, 0, 0)
                elif tick < 70:
                    assert result[1:4] == (0, 0, 0)
                elif bit < 7:
                    assert result[1:4] == (1, 0, 0)
                else:
                    assert result[1:4] == (0, 0, 0)
                assert bool(result[0] & 1) == (bit < 7 or tick < 70)
        seed = crc_byte(seed, byte)
        assert await peek(dut, 0x28) == seed
        assert await peek(dut, 0x2C) == byte
        assert await peek(dut, 0x00) == ((byte << 8) | 3)

    received = 0x96
    await wr(dut, 0x00, 4)
    assert (await cycle(dut))[1:4] == (1, 0, 0)
    for bit in range(8):
        for tick in range(1, 71):
            wire = None
            if tick == 6:
                wire = (received >> bit) & 1
            if tick == 16:
                wire = 1
            result = await cycle(dut, wire=wire)
            if tick < 6:
                assert result[1:4] == (1, 0, 0)
            elif tick < 70:
                assert result[1:4] == (0, 0, 0)
            elif bit < 7:
                assert result[1:4] == (1, 0, 0)
        assert bool(result[0] & 1) == (bit < 7)
    assert await peek(dut, 0x2C) == received
    assert await peek(dut, 0x28) == crc_byte(seed, received)


@cocotb.test()
async def triplets(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await wr(dut, 0x28, 0xA7)
    for ident in [0, 1]:
        for comp in [0, 1]:
            for direction_input in [0, 1]:
                expected = direction_input if ident == 0 and comp == 0 else ident
                await wr(dut, 0x00, (direction_input << 8) | 5)
                assert (await cycle(dut))[1:4] == (1, 0, 0)
                for slot in range(3):
                    bit = ident if slot == 0 else comp
                    release = 6 if slot < 2 or expected else 60
                    for tick in range(1, 71):
                        wire = None
                        if slot < 2 and tick == 6:
                            wire = bit
                        if slot < 2 and tick == 16:
                            wire = 1
                        result = await cycle(dut, wire=wire)
                        if tick < release:
                            assert result[1:4] == (1, 0, 0)
                        elif tick < 70:
                            assert result[1:4] == (0, 0, 0)
                        elif slot < 2:
                            assert result[1:4] == (1, 0, 0)
                        else:
                            assert result[1:4] == (0, 0, 0)
                        if slot == 0 and tick >= 15:
                            assert ((result[0] >> 3) & 1) == ident
                        if slot == 1 and tick >= 15:
                            assert ((result[0] >> 4) & 1) == comp
                            assert ((result[0] >> 5) & 1) == expected
                assert await peek(dut, 0x28) == 0xA7


@cocotb.test()
async def reset_presence_and_short(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await cfg(dut, 4)
    for case in ["none", "presence", "short"]:
        await idle_cycles(dut, 20, wire=1)
        await wr(dut, 0x14, 0xFFF)
        await wr(dut, 0x00, 1)
        result = await cycle(dut)
        assert result[1:4] == (1, 0, 0)
        end = 488 if case == "short" else 960
        for tick in range(1, end + 1):
            wire = None
            if case == "short" and tick == 470:
                wire = 0
            if case == "presence" and tick == 490:
                wire = 0
            if case == "presence" and tick == 560:
                wire = 1
            result = await cycle(dut, wire=wire)
            if tick < 480:
                assert result[1:4] == (1, 0, 0)
            elif tick < 482:
                assert result[1:4] == (1, 1, 0)
            else:
                assert result[1:4] == (0, 0, 0)
            assert bool(result[0] & 1) == (tick < end)
            if tick == 488:
                assert bool(result[0] & 4) == (case == "short")
            if tick == 550:
                assert bool(result[0] & 2) == (case == "presence")
        flags = (await cycle(dut, 0x14))[0]
        assert flags & 1
        assert bool(flags & 2) == (case == "presence")
        assert bool(flags & 4) == (case == "short")


@cocotb.test()
async def recovery_timeout_and_busy_writes(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x0400)
    await idle_cycles(dut, 10, wire=0)
    assert not (await peek(dut, 0x10) & 0x40)
    await wr(dut, 0x00, 0x0102)
    result = await cycle(dut)
    assert result[0] & 1
    assert result[0] & (1 << 16)
    assert result[1:4] == (0, 0, 0)
    for check in range(1, 5):
        result = await cycle(dut)
        assert bool(result[0] & 1) == (check < 4)
        assert bool(result[0] & (1 << 16)) == (check < 4)
    flags = (await cycle(dut, 0x14))[0]
    assert flags & 0x09 == 0x09

    await idle_cycles(dut, 10, wire=1)
    await wr(dut, 0x0C, 0x4000)
    await wr(dut, 0x24, 9)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x00, 0x0102)
    await wr(dut, 0x24, 0x77)
    await wr(dut, 0x04, 0xF0)
    await wr(dut, 0x00, 0xAA03)
    assert await peek(dut, 0x24) == 9
    assert await peek(dut, 0x00) == 0x0102
    assert await peek(dut, 0x14) & 0x80
    await wr(dut, 0x30, 1)
    assert await peek(dut, 0x14) & 0x40
    assert not (await peek(dut, 0x10) & 1)


@cocotb.test()
async def fifo_block_and_stall(dut):
    await start(dut)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x0C, 0x4000)
    await wr(dut, 0x28, 0)
    data = [0xFF, 0x00, 0xA5, 0x3C]
    for index, byte in enumerate(data):
        await wr(dut, 0x1C, byte)
        assert ((await peek(dut, 0x10) >> 8) & 7) == index + 1
    await wr(dut, 0x1C, 0x77)
    assert await peek(dut, 0x14) & 0x100
    assert await peek(dut, 0x1C) == 0

    await wr(dut, 0x24, 4)
    await wr(dut, 0x00, 6)
    await wait_done(dut)
    status = await peek(dut, 0x10)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    assert await peek(dut, 0x24) == 0
    expected_crc = 0
    for byte in data:
        expected_crc = crc_byte(expected_crc, byte)
    assert await peek(dut, 0x28) == expected_crc
    assert await peek(dut, 0x2C) == data[-1]

    await wr(dut, 0x1C, 0xFF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x00, 6)
    await wait_done(dut)
    await idle_cycles(dut, 2)
    assert await peek(dut, 0x14) & 0x20
    assert await peek(dut, 0x24) == 1
    assert ((await peek(dut, 0x10) >> 12) & 7) == 4

    for index, byte in enumerate(data):
        assert await peek(dut, 0x20) == byte
        assert await rd(dut, 0x20) == byte
        assert ((await peek(dut, 0x10) >> 12) & 7) == 3 - index
    assert await rd(dut, 0x20) == 0
    assert await peek(dut, 0x14) & 0x200

    await cfg(dut, 8)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    result = await cycle(dut)
    assert result[0] & 1
    assert result[0] & (1 << 17)
    assert result[1:4] == (0, 0, 0)
    await idle_cycles(dut, 10)
    await wr(dut, 0x1C, 0x69)
    await wait_done(dut)
    assert await peek(dut, 0x24) == 0
    assert await rd(dut, 0x20) == 0x69

    await cfg(dut, 0)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x14, 0xFFF)
    await wr(dut, 0x00, 6)
    await wait_done(dut)
    await idle_cycles(dut, 2)
    assert await peek(dut, 0x14) & 0x10
    assert await peek(dut, 0x24) == 1
