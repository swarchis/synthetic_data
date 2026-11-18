import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, ClockCycles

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


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def cycle(dut, addr=STATUS, sel=0, enable=0, write=0, data=0, wire=None):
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


async def put(dut, addr, data):
    await cycle(dut, addr, 1, 0, 1, data)
    return await cycle(dut, addr, 1, 1, 1, data)


async def get(dut, addr):
    value = await cycle(dut, addr, 1, 0, 0)
    await cycle(dut, addr, 1, 1, 0)
    return value


async def peek(dut, addr):
    return await cycle(dut, addr)


async def cfg(dut, value):
    await put(dut, CFG, value | ((value ^ 15) << 4))


def pins(dut):
    return (int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.spu_o.value))


def crc_bit(value, bit):
    return (value >> 1) ^ (0x8C if ((value ^ bit) & 1) else 0)


def crc_byte(value, byte):
    for bit in range(8):
        value = crc_bit(value, (byte >> bit) & 1)
    return value


async def wait_idle(dut, limit=10000):
    for unused in range(limit):
        status = await cycle(dut)
        if not (status & 1):
            return status
    assert False, "command did not finish"


async def wait_status(dut, mask, expected, limit=10000):
    for unused in range(limit):
        status = await cycle(dut)
        if (status & mask) == expected:
            return status
    assert False, "status condition did not occur"


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    expected = {
        CMD: 0,
        CFG: 0,
        DIV: 0x1863,
        LINE: 0x4003,
        STATUS: 0x40,
        INTE: 0,
        TXDATA: 0,
        RXDATA: 0,
        BCNT: 0,
        CRC: 0,
        RDATA: 0,
        CTRL: 0,
    }
    for addr in expected:
        assert await peek(dut, addr) == expected[addr]
    assert await peek(dut, INTF) == 0x800
    assert pins(dut) == (0, 0, 0)
    assert int(dut.IRQ.value) == 0

    await put(dut, DIV, 0xABCD1234)
    assert await peek(dut, DIV) == 0x1234
    await put(dut, LINE, 0xFFFFA5F7)
    assert await peek(dut, LINE) == 0xA507
    await put(dut, BCNT, 0x123456A9)
    await put(dut, CRC, 0x123456B6)
    await put(dut, INTE, 0xFFFFF000)
    assert await peek(dut, INTE) == 0
    assert await peek(dut, BCNT) == 0xA9
    assert await peek(dut, CRC) == 0xB6

    await cfg(dut, 5)
    assert await peek(dut, CFG) == 5
    await put(dut, CFG, 0x55)
    assert await peek(dut, CFG) == 5
    assert (await peek(dut, INTF)) & 0x80

    await put(dut, INTF, 0xFFF)
    assert await peek(dut, INTF) == 0x800
    await put(dut, INTE, 0x80)
    await put(dut, CMD, 0xFA00)
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, INTF) == 0x880
    assert int(dut.IRQ.value) == 1
    assert await peek(dut, CMD) == 0
    await put(dut, INTF, 0x80)
    assert int(dut.IRQ.value) == 1
    await cycle(dut)
    assert int(dut.IRQ.value) == 0

    await put(dut, DIV | 0xABCD0003, 0xBEEF)
    assert await peek(dut, 0xF1230008) == 0xBEEF
    for addr in (0x34, 0x38, 0x3C, 0x40, 0x100, 0xFFFF):
        assert await peek(dut, addr) == 0
        await put(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, DIV) == 0xBEEF
    await put(dut, STATUS, 0xFFFFFFFF)
    await put(dut, RDATA, 0xFFFFFFFF)
    await put(dut, RXDATA, 0xFFFFFFFF)
    assert await peek(dut, RDATA) == 0

    await put(dut, BCNT, 0)
    for op in (0, 6, 7, 8, 15):
        await put(dut, INTF, 0x80)
        await put(dut, CMD, 0xAA00 | op)
        assert await peek(dut, CMD) == 0
        assert (await peek(dut, INTF)) & 0x80


@cocotb.test()
async def input_filter(dut):
    await start(dut)
    for filt in (0, 1, 3, 7, 15):
        await cycle(dut, wire=1)
        await put(dut, LINE, 0x4000 | filt)
        for unused in range(20):
            await cycle(dut)
        assert (await peek(dut, STATUS)) & 0x40

        if filt:
            for unused in range(filt):
                status = await cycle(dut, wire=0)
                assert status & 0x40
            for unused in range(filt + 5):
                status = await cycle(dut, wire=1)
                assert status & 0x40

        for edge in range(filt + 3):
            status = await cycle(dut, wire=0)
            assert bool(status & 0x40) == (edge < filt + 2)
        for edge in range(filt + 3):
            status = await cycle(dut, wire=1)
            assert bool(status & 0x40) == (edge == filt + 2)


@cocotb.test()
async def bit_timing_and_pullups(dut):
    await start(dut)
    await put(dut, DIV, 0)
    await put(dut, LINE, 0x4000)

    for od in (0, 1):
        for bit in (0, 1):
            for apu in (0, 1):
                await cfg(dut, od | (apu << 2))
                await put(dut, CMD, 0xF000 | (bit << 8) | 2)
                assert pins(dut) == (0, 0, 0)
                release = (4 if bit else 30) if od else (6 if bit else 60)
                end = (36 if bit else 40) if od else 70
                sample = 8 if od else 15
                for tick in range(end + 1):
                    status = await cycle(dut)
                    if tick < release:
                        assert pins(dut) == (1, 0, 0)
                    elif apu and tick < release + 2:
                        assert pins(dut) == (1, 1, 0)
                    else:
                        assert pins(dut) == (0, 0, 0)
                    assert bool(status & 1) == (tick < end)
                    if tick >= sample:
                        assert bool(status & 8) == bool(bit)
                await cycle(dut)

    await cfg(dut, 2)
    await put(dut, CMD, 0x0102)
    for tick in range(71):
        status = await cycle(dut)
        if tick < 6:
            assert pins(dut) == (1, 0, 0)
        else:
            assert pins(dut) == (1, 1, 1)
            assert status & 0x80
    assert await peek(dut, CFG) == 2
    await put(dut, CMD, 0x0107)
    assert pins(dut) == (1, 1, 1)
    assert await peek(dut, CFG) == 2
    await put(dut, CMD, 0x0102)
    assert pins(dut) == (0, 0, 0)
    assert await peek(dut, CFG) == 0
    await put(dut, CTRL, 1)
    assert pins(dut) == (0, 0, 0)


@cocotb.test()
async def divisor_recovery_and_abort(dut):
    await start(dut)
    await put(dut, DIV, 3)
    await put(dut, LINE, 0x0300)
    await put(dut, CMD, 0x0102)
    for edge in range(1, 5):
        status = await cycle(dut)
        assert status & 1
        assert pins(dut) == ((1, 0, 0) if edge == 4 else (0, 0, 0))
    await put(dut, BCNT, 77)
    assert await peek(dut, BCNT) == 0
    await put(dut, CFG, 0xF0)
    assert (await peek(dut, INTF)) & 0x80
    await put(dut, TXDATA, 0x12)
    await put(dut, CTRL, 1)
    assert pins(dut) == (0, 0, 0)
    status = await peek(dut, STATUS)
    assert not (status & 1)
    assert (status & 0x700) == 0
    flags = await peek(dut, INTF)
    assert flags & 0x40
    assert not (flags & 1)

    await put(dut, DIV, 0)
    await put(dut, INTF, 0xFFF)
    for unused in range(6):
        await cycle(dut, wire=0)
    assert not ((await peek(dut, STATUS)) & 0x40)
    await put(dut, CMD, 0x0102)
    status = await cycle(dut)
    assert (status & 0x10001) == 0x10001
    assert pins(dut) == (0, 0, 0)
    for unused in range(2):
        status = await cycle(dut)
        assert (status & 0x10001) == 0x10001
    status = await cycle(dut)
    assert not (status & 0x10001)
    flags = await cycle(dut, INTF)
    assert (flags & 9) == 9

    await put(dut, INTF, 0xFFF)
    await put(dut, LINE, 0)
    await put(dut, CMD, 0x0102)
    status = await cycle(dut)
    assert not (status & 1)
    flags = await cycle(dut, INTF)
    assert (flags & 9) == 9
    for unused in range(5):
        await cycle(dut, wire=1)


@cocotb.test()
async def byte_commands_and_crc(dut):
    await start(dut)
    await put(dut, DIV, 0)
    await put(dut, LINE, 0x4000)
    await put(dut, CRC, 0x53)
    crc = 0x53

    for byte in (0x00, 0xFF, 0xA5, 0x3C):
        await put(dut, CMD, (byte << 8) | 3)
        for tick in range(8 * 70 + 1):
            status = await cycle(dut)
            if tick < 8 * 70:
                slot = tick // 70
                local = tick % 70
                release = 6 if (byte >> slot) & 1 else 60
                assert pins(dut) == ((1, 0, 0) if local < release else (0, 0, 0))
                assert status & 1
            else:
                assert not (status & 1)
                assert pins(dut) == (0, 0, 0)
        crc = crc_byte(crc, byte)
        assert await peek(dut, CRC) == crc
        assert await peek(dut, RDATA) == byte
        assert await peek(dut, CMD) == (byte << 8) | 3

    for byte in (0x96, 0x01, 0xFE, 0x00, 0xFF):
        await put(dut, CMD, 4)
        for tick in range(8 * 70 + 1):
            slot = min(tick // 70, 7)
            local = tick % 70
            wire = 0 if local >= 1 and local <= 20 and not ((byte >> slot) & 1) else 1
            status = await cycle(dut, wire=wire)
            if tick < 8 * 70:
                assert status & 1
                assert pins(dut) == ((1, 0, 0) if local < 6 else (0, 0, 0))
            else:
                assert not (status & 1)
        crc = crc_byte(crc, byte)
        assert await peek(dut, RDATA) == byte
        assert await peek(dut, CRC) == crc


@cocotb.test()
async def reset_presence_and_short(dut):
    await start(dut)
    await put(dut, DIV, 0)
    await put(dut, LINE, 0x4000)
    for od in (0, 1):
        for mode in (0, 1, 2):
            await cfg(dut, od | 4 | 2)
            await put(dut, CMD, 1)
            lead = 10 if od else 0
            release = lead + (280 if od else 480)
            short = release + (3 if od else 8)
            presence = release + (34 if od else 70)
            end = presence + (160 if od else 410)
            emode = 2 if od else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
            if emode == 2:
                end = short
            for tick in range(end + 1):
                wire = 1
                if mode == 2 and tick >= release - 4:
                    wire = 0
                if mode == 1 and short + 1 <= tick <= presence + 4:
                    wire = 0
                if tick == 0:  # FIX(tick0): the edge after the CMD access edge is the command start edge, tick 0 (spec 270, 207-210); the original observed it with the CFG peek and then called the NEXT edge tick 0
                    assert await peek(dut, CFG) == (od | 4)
                    status = None
                else:
                    status = await cycle(dut, wire=wire)
                if tick < lead:
                    assert pins(dut) == (0, 0, 0)
                elif tick < release:
                    assert pins(dut) == (1, 0, 0)
                elif tick < release + 2:
                    assert pins(dut) == (1, 1, 0)
                else:
                    assert pins(dut) == (0, 0, 0)
                if status is None:
                    continue
                assert bool(status & 1) == (tick < end)
                if tick >= short:
                    assert bool(status & 4) == (emode == 2)
                if emode != 2 and tick >= presence:
                    assert bool(status & 2) == (emode == 1)
            await cycle(dut, wire=1)
            flags = await peek(dut, INTF)
            assert flags & 1
            if emode == 1:
                assert flags & 2
            if emode == 2:
                assert flags & 4
            await put(dut, INTF, 0xFFF)
            for unused in range(5):
                await cycle(dut, wire=1)


@cocotb.test()
async def fifo_block_and_stall(dut):
    await start(dut)
    await put(dut, DIV, 0)
    await put(dut, LINE, 0x4000)
    await put(dut, CRC, 0)
    values = (0xA5, 0x00, 0xFF, 0x3C)
    for index, value in enumerate(values):
        await put(dut, TXDATA, value)
        status = await peek(dut, STATUS)
        assert ((status >> 8) & 7) == index + 1
    await put(dut, TXDATA, 0x99)
    assert (await peek(dut, INTF)) & 0x100
    await put(dut, BCNT, 4)
    await put(dut, CMD, 6)
    await wait_idle(dut, 3000)
    status = await peek(dut, STATUS)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    assert await peek(dut, BCNT) == 0
    expected_crc = 0
    for value in values:
        expected_crc = crc_byte(expected_crc, value)
    assert await peek(dut, CRC) == expected_crc
    assert await peek(dut, RDATA) == values[-1]

    await put(dut, TXDATA, 0x55)
    await put(dut, BCNT, 1)
    await put(dut, INTF, 0xFFF)
    await put(dut, CMD, 6)
    await wait_idle(dut, 1000)
    await cycle(dut)
    assert (await peek(dut, INTF)) & 0x21 == 0x21
    assert await peek(dut, BCNT) == 1
    assert ((await peek(dut, STATUS)) >> 12) & 7 == 4

    await cfg(dut, 8)
    await put(dut, TXDATA, 0x69)
    await put(dut, CMD, 6)
    await wait_status(dut, 0x20000, 0x20000, 1000)
    assert pins(dut) == (0, 0, 0)
    assert await get(dut, RXDATA) == values[0]
    await wait_idle(dut, 20)
    assert await peek(dut, BCNT) == 0
    for value in (values[1], values[2], values[3], 0x69):
        assert await get(dut, RXDATA) == value
    assert await peek(dut, RXDATA) == 0
    await put(dut, INTF, 0xFFF)
    assert await get(dut, RXDATA) == 0
    assert (await peek(dut, INTF)) & 0x200

    await put(dut, BCNT, 1)
    await put(dut, CMD, 6)
    await wait_status(dut, 0x20000, 0x20000, 20)
    await put(dut, TXDATA, 0xD2)
    await wait_idle(dut, 1000)
    assert await get(dut, RXDATA) == 0xD2

    await cfg(dut, 0)
    await put(dut, BCNT, 1)
    await put(dut, INTF, 0xFFF)
    await put(dut, CMD, 6)
    await wait_idle(dut, 20)
    await cycle(dut)
    assert (await peek(dut, INTF)) & 0x11 == 0x11
    assert await peek(dut, BCNT) == 1
