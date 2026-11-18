import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random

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


async def start(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    for _ in range(3):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        assert int(dut.PREADY.value) == 1
        assert int(dut.ow_oe.value) == 0
        assert int(dut.ow_o.value) == 0
        assert int(dut.spu_o.value) == 0
        assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, value):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = value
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
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return value


async def peek(dut, addr, psel=0, penable=0, pwrite=0):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = psel
    dut.PENABLE.value = penable
    dut.PWRITE.value = pwrite
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def cfg(dut, value):
    await write(dut, CFG, value | ((value ^ 15) << 4))


async def idle_cycles(dut, count):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    for _ in range(count):
        await RisingEdge(dut.PCLK)
        await ReadOnly()


async def wait_done(dut, limit=10000):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    for _ in range(limit):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if not (int(dut.PRDATA.value) & 1):
            return
    assert False, "command did not finish"


def crc_bits(initial, bits):
    value = initial
    for bit in bits:
        feedback = (value & 1) ^ bit
        value = (value >> 1) ^ (0x8C if feedback else 0)
    return value


def pins(dut):
    return (int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.spu_o.value))


@cocotb.test()
async def registers_fifo_interrupts(dut):
    await start(dut)
    for addr, expected in [
        (CMD, 0), (CFG, 0), (DIV, 0x1863), (LINE, 0x4003),
        (STATUS, 0x40), (INTE, 0), (TXDATA, 0), (RXDATA, 0),
        (BCNT, 0), (CRC, 0), (RDATA, 0), (CTRL, 0),
    ]:
        assert await peek(dut, addr) == expected

    assert await peek(dut, 0x34) == 0
    assert await peek(dut, 0x40) == 0
    assert await peek(dut, 0x10008) == 0x1863
    assert await peek(dut, 0xFFFF000B, 1, 0, 1) == 0x1863

    await write(dut, DIV, 0xA5F01234)
    assert await read(dut, 0xFFFF0009) == 0x1234
    await write(dut, LINE, 0xABCD5AFD)
    assert await read(dut, LINE) == 0x5A0D
    await write(dut, BCNT, 0xABCDEF75)
    await write(dut, CRC, 0x123456A6)
    assert await read(dut, BCNT) == 0x75
    assert await read(dut, CRC) == 0xA6
    await write(dut, STATUS, 0xFFFFFFFF)
    await write(dut, RDATA, 0xFFFFFFFF)
    assert await read(dut, RDATA) == 0
    await write(dut, 0x48, 0)
    assert await read(dut, DIV) == 0x1234

    await cfg(dut, 9)
    assert await read(dut, CFG) == 9
    await write(dut, CFG, 0x99)
    assert await read(dut, CFG) == 9
    assert (await read(dut, INTF)) & 0x80

    await write(dut, INTF, 0xFFF)
    for op in [0, 7, 8, 9, 10, 11, 12, 13, 14, 15]:
        await write(dut, CMD, 0xA500 | op)
        assert await read(dut, CMD) == 0
        assert (await read(dut, INTF)) & 0x80
        await write(dut, INTF, 0x80)
    await write(dut, BCNT, 0)
    await write(dut, CMD, 6)
    assert await read(dut, CMD) == 0
    assert (await read(dut, INTF)) & 0x80

    await write(dut, CTRL, 6)
    await write(dut, INTF, 0xFFF)
    for index, value in enumerate([0x31, 0x42, 0x53, 0x64]):
        await write(dut, TXDATA, 0xAB00 | value)
        assert ((await read(dut, STATUS)) >> 8) & 7 == index + 1
    await write(dut, TXDATA, 0xFF)
    assert ((await read(dut, STATUS)) >> 8) & 7 == 4
    assert (await read(dut, INTF)) & 0x100
    assert await read(dut, TXDATA) == 0
    await write(dut, CTRL, 2)
    assert ((await read(dut, STATUS)) >> 8) & 7 == 0
    assert await read(dut, RXDATA) == 0
    assert (await read(dut, INTF)) & 0x200

    await write(dut, INTE, 0x100)
    await idle_cycles(dut, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, INTF, 0x100)
    assert int(dut.IRQ.value) == 1
    await idle_cycles(dut, 1)
    assert int(dut.IRQ.value) == 0
    await write(dut, INTE, 0xFFFFF800)
    assert await read(dut, INTE) == 0x800
    await idle_cycles(dut, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, INTF, 0x800)
    assert (await read(dut, INTF)) & 0x800


@cocotb.test()
async def input_filter_model(dut):
    await start(dut)
    rng = Random(193)
    for filt in [0, 1, 3, 7, 15]:
        await write(dut, LINE, 0x4000 | filt)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = STATUS
        dut.ow_i.value = 1
        for _ in range(25):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
        first = 1
        second = 1
        filtered = 1
        count = 0
        level = 1
        remaining = 0
        for cycle in range(350):
            await FallingEdge(dut.PCLK)
            if remaining == 0:
                level ^= 1
                remaining = rng.randrange(1, 24)
            remaining -= 1
            dut.ow_i.value = level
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
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            got = (int(dut.PRDATA.value) >> 6) & 1
            assert got == filtered, (filt, cycle, got, filtered)


async def check_slots(dut, op, data, od, apu, spu):
    await cfg(dut, od | (apu << 2) | (spu << 1))
    await write(dut, CMD, (data << 8) | op)
    a = 4 if od else 6
    c = 30 if od else 60
    sample = 8 if od else 15
    if op == 2:
        kinds = ["read" if data & 1 else "zero"]
    elif op == 3:
        kinds = ["one" if (data >> i) & 1 else "zero" for i in range(8)]
    else:
        kinds = ["read"] * 8
    lengths = []
    for kind in kinds:
        if od:
            lengths.append(36 if kind == "read" else (34 if kind == "one" else 40))
        else:
            lengths.append(70)
    starts = []
    total = 0
    for length in lengths:
        starts.append(total)
        total += length

    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    index = 0
    for tick in range(total + 1):
        if tick:
            await FallingEdge(dut.PCLK)
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        if tick == total:
            expected = (1, 1, 1) if spu and op in [2, 3] else (0, 0, 0)
            assert (status & 1) == 0
        else:
            while index + 1 < len(starts) and tick >= starts[index + 1]:
                index += 1
            local = tick - starts[index]
            release = c if kinds[index] == "zero" else a
            strong = bool(spu and op in [2, 3] and index == len(kinds) - 1)
            if local < release:
                expected = (1, 0, 0)
            elif strong:
                expected = (1, 1, 1)
            elif apu and local < release + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert status & 1
        assert pins(dut) == expected, (op, od, apu, spu, tick, pins(dut), expected)
        assert ((status >> 7) & 1) == expected[2]
        if op == 2 and tick >= sample:
            assert ((status >> 3) & 1) == (data & 1)

    await idle_cycles(dut, 1)
    assert (await read(dut, INTF)) & 1


@cocotb.test()
async def slots_crc_pullups_and_speed(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0x5A)
    expected_crc = 0x5A

    for od, apu, op, data in [
        (0, 0, 2, 0), (0, 1, 2, 1), (1, 0, 2, 0), (1, 1, 2, 1),
        (0, 0, 3, 0xA5), (1, 1, 3, 0x96),
        (0, 1, 4, 0), (1, 0, 4, 0),
    ]:
        await write(dut, INTF, 0xFFF)
        await check_slots(dut, op, data, od, apu, 0)
        if op == 3:
            bits = [(data >> i) & 1 for i in range(8)]
            expected_crc = crc_bits(expected_crc, bits)
            assert await read(dut, RDATA) == data
        elif op == 4:
            expected_crc = crc_bits(expected_crc, [1] * 8)
            assert await read(dut, RDATA) == 0xFF
        assert await read(dut, CRC) == expected_crc
        assert await read(dut, CMD) == ((data << 8) | op)

    await check_slots(dut, 2, 1, 0, 1, 1)
    assert await read(dut, CFG) == 6
    await write(dut, CMD, 0xF)
    assert pins(dut) == (1, 1, 1)
    assert await read(dut, CFG) == 6
    await cfg(dut, 6)
    assert pins(dut) == (1, 1, 1)
    await cfg(dut, 4)
    assert pins(dut) == (0, 0, 0)
    await check_slots(dut, 3, 0x80, 1, 0, 1)
    await write(dut, CMD, 4)
    assert pins(dut) == (0, 0, 0)
    assert await read(dut, CFG) == 1
    await wait_done(dut)


@cocotb.test()
async def triplet_directions(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0x69)
    for identity in [0, 1]:
        for complement in [0, 1]:
            for direction_input in [0, 1]:
                direction = direction_input if identity == 0 and complement == 0 else identity
                if identity == 1 and complement == 1:
                    direction = 1
                await write(dut, CMD, (direction_input << 8) | 5)
                await FallingEdge(dut.PCLK)
                dut.PSEL.value = 0
                dut.PENABLE.value = 0
                dut.PADDR.value = STATUS
                for tick in range(211):
                    if tick:
                        await FallingEdge(dut.PCLK)
                    low = (identity == 0 and 1 <= tick <= 25) or (
                        complement == 0 and 71 <= tick <= 95
                    )
                    dut.ow_i.value = 0 if low else 1
                    await RisingEdge(dut.PCLK)
                    await ReadOnly()
                    status = int(dut.PRDATA.value)
                    if tick >= 15:
                        assert ((status >> 3) & 1) == identity
                    if tick >= 85:
                        assert ((status >> 4) & 1) == complement
                        assert ((status >> 5) & 1) == direction
                    if 140 <= tick < 210:
                        local = tick - 140
                        release = 6 if direction else 60
                        assert pins(dut) == ((1, 0, 0) if local < release else (0, 0, 0))
                    if tick == 210:
                        assert (status & 1) == 0
                assert await read(dut, CRC) == 0x69
                assert await read(dut, RDATA) == 0


async def reset_case(dut, od, apu, mode):
    await cfg(dut, od | (apu << 2) | 2)
    await write(dut, CMD, 0xA501)
    assert await read(dut, CFG) == (od | (apu << 2))
    # The CFG read consumed cycles, so this helper is not used for waveform timing.


@cocotb.test()
async def reset_waveforms(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    for od, apu, mode in [(0, 0, "none"), (0, 1, "presence"),
                          (0, 1, "short"), (1, 1, "none")]:
        await write(dut, INTF, 0xFFF)
        await cfg(dut, od | (apu << 2) | 2)
        await write(dut, CMD, 0xA501)
        g = 10 if od else 0
        h = 280 if od else 480
        si = 3 if od else 8
        presence = 34 if od else 70
        end = g + h + presence + (160 if od else 410)
        release = g + h
        emode = "short" if od else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
        if emode == "short":
            end = release + si
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = STATUS
        for tick in range(end + 1):
            if tick:
                await FallingEdge(dut.PCLK)
            low = (mode == "short" and release - 5 <= tick) or (
                mode == "presence" and release + 15 <= tick <= release + 85
            )
            dut.ow_i.value = 0 if low else 1
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            status = int(dut.PRDATA.value)
            if g <= tick < release:
                expected = (1, 0, 0)
            elif apu and release <= tick < release + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert pins(dut) == expected, (od, mode, tick, pins(dut), expected)
            assert (status & 1) == (0 if tick == end else 1)
            if tick >= release + si:
                assert ((status >> 2) & 1) == (emode == "short")
            if emode != "short" and tick >= release + presence:
                assert ((status >> 1) & 1) == (emode == "presence")
        await idle_cycles(dut, 1)
        flags = await read(dut, INTF)
        assert flags & 1
        assert bool(flags & 2) == (emode == "presence")
        assert bool(flags & 4) == (emode == "short")
        assert await read(dut, CFG) == (od | (apu << 2))
        await FallingEdge(dut.PCLK)
        dut.ow_i.value = 1
        await idle_cycles(dut, 10)


@cocotb.test()
async def timeout_rejection_and_abort(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x0500)
    await cfg(dut, 2)
    await FallingEdge(dut.PCLK)
    dut.ow_i.value = 0
    await idle_cycles(dut, 8)
    assert ((await read(dut, STATUS)) >> 6) & 1 == 0
    await write(dut, INTF, 0xFFF)
    await write(dut, CMD, 0x102)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = STATUS
    for tick in range(6):
        if tick:
            await FallingEdge(dut.PCLK)
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        assert pins(dut) == (0, 0, 0)
        assert bool(status & 1) == (tick < 5)
        assert bool(status & (1 << 16)) == (tick < 5)
    await idle_cycles(dut, 1)
    flags = await read(dut, INTF)
    assert flags & 9 == 9
    assert await read(dut, CFG) == 2

    await FallingEdge(dut.PCLK)
    dut.ow_i.value = 1
    await idle_cycles(dut, 8)
    await write(dut, DIV, 0x0010)
    await write(dut, BCNT, 9)
    await write(dut, TXDATA, 0x42)
    await write(dut, INTF, 0xFFF)
    await write(dut, CMD, 0xA503)
    await write(dut, CMD, 0x102)
    assert await read(dut, CMD) == 0xA503
    await cfg(dut, 0)
    assert await read(dut, CFG) == 2
    await write(dut, BCNT, 5)
    assert await read(dut, BCNT) == 9
    assert (await read(dut, INTF)) & 0x80
    await write(dut, CTRL, 1)
    assert pins(dut) == (0, 0, 0)
    assert await read(dut, CFG) == 0
    status = await read(dut, STATUS)
    assert (status & 1) == 0
    assert ((status >> 8) & 7) == 0
    flags = await read(dut, INTF)
    assert flags & 0x40
    assert not (flags & 1)


@cocotb.test()
async def block_transfer_fifos(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0)
    values = [0x00, 0xA5, 0xFF, 0x36]
    for value in values:
        await write(dut, TXDATA, value)
    await write(dut, BCNT, 4)
    await write(dut, CMD, 6)
    await wait_done(dut, 4000)
    assert await read(dut, BCNT) == 0
    status = await read(dut, STATUS)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    expected = crc_bits(0, [(value >> i) & 1 for value in values for i in range(8)])
    assert await read(dut, CRC) == expected
    assert await read(dut, RDATA) == values[-1]
    assert await peek(dut, RXDATA) == values[0]
    assert await peek(dut, RXDATA, 1, 0, 0) == values[0]
    assert ((await read(dut, STATUS)) >> 12) & 7 == 4
    for value in values:
        assert await read(dut, RXDATA) == value
    assert ((await read(dut, STATUS)) >> 12) & 7 == 0

    await write(dut, INTF, 0xFFF)
    await write(dut, BCNT, 2)
    await write(dut, CMD, 6)
    await wait_done(dut, 20)
    await idle_cycles(dut, 1)
    flags = await read(dut, INTF)
    assert flags & 0x11 == 0x11
    assert await read(dut, BCNT) == 2

    await cfg(dut, 8)
    await write(dut, INTF, 0xFFF)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await idle_cycles(dut, 4)
    status = await read(dut, STATUS)
    assert status & 1
    assert status & (1 << 17)
    assert pins(dut) == (0, 0, 0)
    await write(dut, TXDATA, 0x5A)
    await wait_done(dut, 1000)
    assert await read(dut, BCNT) == 0
    assert await read(dut, RXDATA) == 0x5A

    await cfg(dut, 0)
    for value in [1, 2, 3, 4]:
        await write(dut, TXDATA, value)
    await write(dut, BCNT, 4)
    await write(dut, CMD, 6)
    await wait_done(dut, 4000)
    assert ((await read(dut, STATUS)) >> 12) & 7 == 4
    await write(dut, INTF, 0xFFF)
    await write(dut, TXDATA, 0xCC)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await wait_done(dut, 1000)
    await idle_cycles(dut, 1)
    assert (await read(dut, INTF)) & 0x21 == 0x21
    assert await read(dut, BCNT) == 1
    for value in [1, 2, 3, 4]:
        assert await read(dut, RXDATA) == value
