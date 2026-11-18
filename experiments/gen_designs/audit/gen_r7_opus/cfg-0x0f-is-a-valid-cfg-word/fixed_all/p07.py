import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer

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
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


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
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return value


async def idle_cycles(dut, count):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    for _ in range(count):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if _ + 1 < count:
            await FallingEdge(dut.PCLK)


async def cfg_write(dut, value):
    await write(dut, CFG, value | (((~value) & 15) << 4))


async def wait_idle(dut, limit=4000):
    for _ in range(limit):
        status = await read(dut, STATUS)
        if not (status & 1):
            return status
    assert False, "command did not finish"


def crc_byte(crc, value):
    for bit in range(8):
        feedback = (crc ^ (value >> bit)) & 1
        crc = (crc >> 1) ^ (0x8C if feedback else 0)
    return crc


def drive(dut):
    return (int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.spu_o.value))


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    expected = {
        CMD: 0, CFG: 0, DIV: 0x1863, LINE: 0x4003,
        STATUS: 0x40, INTE: 0, TXDATA: 0, RXDATA: 0,
        BCNT: 0, CRC: 0, RDATA: 0, CTRL: 0,
    }
    for addr in expected:
        assert await read(dut, addr) == expected[addr]
    assert await read(dut, INTF) & 0x800

    await write(dut, DIV, 0xDEAD1234)
    assert await read(dut, 0xABCD000B) == 0x1234
    await write(dut, LINE, 0xFFFFA5F7)
    assert await read(dut, LINE) == 0xA507
    await write(dut, BCNT, 0x123456AB)
    await write(dut, CRC, 0x123456CD)
    await write(dut, INTE, 0xFFFFF555)
    assert await read(dut, BCNT) == 0xAB
    assert await read(dut, CRC) == 0xCD
    assert await read(dut, INTE) == 0x555
    for addr in (0x34, 0x38, 0x3C, 0x40, 0x10040):
        assert await read(dut, addr) == 0
        await write(dut, addr, 0xFFFFFFFF)
    assert await read(dut, DIV) == 0x1234

    for value in range(16):
        await cfg_write(dut, value)
        assert await read(dut, CFG) == value
        await write(dut, CFG, value)
        assert await read(dut, CFG) == value
        assert bool((await read(dut, INTF)) & 0x80) == (value != 15)  # FIX(cfg-0x0f): 0x0F has PWDATA[7:4]=0x0 = ~0xF, a valid complement-checked word (spec 100-101), so it is accepted
        await write(dut, INTF, 0x80)
    await cfg_write(dut, 0)

    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        await write(dut, CMD, 0xA5F0 | op)
        assert await read(dut, CMD) == 0
        assert (await read(dut, INTF)) & 0x80
        await write(dut, INTF, 0x80)
    await write(dut, BCNT, 0)
    await write(dut, CMD, 6)
    assert await read(dut, CMD) == 0
    assert (await read(dut, INTF)) & 0x80

    await write(dut, INTE, 0)
    await write(dut, INTF, 0xFFF)
    assert (await read(dut, INTF)) == 0x800
    await write(dut, INTE, 0x800)
    await idle_cycles(dut, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, INTE, 0)
    await idle_cycles(dut, 2)
    assert int(dut.IRQ.value) == 0

    for byte in (0x12, 0x34, 0x56, 0x78):
        await write(dut, TXDATA, byte)
    assert ((await read(dut, STATUS)) >> 8) & 7 == 4
    await write(dut, TXDATA, 0x9A)
    assert (await read(dut, INTF)) & 0x100
    await write(dut, INTF, 0x900)
    assert not ((await read(dut, INTF)) & 0x900)
    await write(dut, CTRL, 2)
    assert ((await read(dut, STATUS)) >> 8) & 7 == 0
    assert (await read(dut, INTF)) & 0x800
    assert await read(dut, RXDATA) == 0
    assert (await read(dut, INTF)) & 0x200

    await write(dut, STATUS, 0xFFFFFFFF)
    await write(dut, RDATA, 0xFFFFFFFF)
    await write(dut, RXDATA, 0xFFFFFFFF)
    assert await read(dut, RDATA) == 0
    assert ((await read(dut, STATUS)) & 0x3FFFF) == 0x40


@cocotb.test()
async def input_filter(dut):
    await start(dut)
    for filt in (0, 1, 3, 7, 15):
        await write(dut, LINE, 0x4000 | filt)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = STATUS
        dut.ow_i.value = 1
        for _ in range(25):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            await FallingEdge(dut.PCLK)

        ff1 = 1
        ff2 = 1
        filtered = 1
        count = 0
        levels = []
        for length in (1, 2, filt + 1, filt + 2, 20, 3, 18):
            levels += [0] * length + [1] * 22
        for level in levels:
            dut.ow_i.value = level
            await RisingEdge(dut.PCLK)
            old1 = ff1
            old2 = ff2
            ff1 = level
            ff2 = old1
            if old2 == filtered:
                count = 0
            elif count >= filt:
                filtered = old2
                count = 0
            else:
                count += 1
            await ReadOnly()
            actual = (int(dut.PRDATA.value) >> 6) & 1
            assert actual == filtered, (filt, level, actual, filtered)
            assert drive(dut) == (0, 0, 0)
            await FallingEdge(dut.PCLK)


async def run_slots(dut, op, data, speed, apu, spu, incoming):
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await cfg_write(dut, speed | (apu << 2) | (spu << 1))
    await write(dut, CRC, 0x5A)
    await write(dut, CMD, (data << 8) | op)

    if op == 2:
        bits = [data & 1]
        kinds = ["read" if bits[0] else "zero"]
    elif op == 3:
        bits = [(data >> i) & 1 for i in range(8)]
        kinds = ["one" if b else "zero" for b in bits]
    else:
        bits = [(incoming >> i) & 1 for i in range(8)]
        kinds = ["read"] * 8

    a = 4 if speed else 6
    c = 30 if speed else 60
    sample = 8 if speed else 15
    lengths = []
    for kind in kinds:
        if speed:
            lengths.append(34 if kind == "one" else 40 if kind == "zero" else 36)
        else:
            lengths.append(70)

    starts = []
    total = 0
    for length in lengths:
        starts.append(total)
        total += length

    for tick in range(total + 1):
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = STATUS

        index = len(starts) - 1
        for i in range(len(starts)):
            if tick < starts[i] + lengths[i]:
                index = i
                break
        local = tick - starts[index]
        kind = kinds[index]
        external = 1
        if op == 4 and bits[index] == 0 and 1 <= local <= sample + 2:
            external = 0
        dut.ow_i.value = external

        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        assert int(dut.PREADY.value) == 1
        if tick == total:
            assert not (status & 1)
            expected_drive = (1, 1, 1) if spu and op in (2, 3) else (0, 0, 0)
        else:
            assert status & 1
            release = c if kind == "zero" else a
            if local < release:
                expected_drive = (1, 0, 0)
            elif spu and op in (2, 3) and index == len(starts) - 1:
                expected_drive = (1, 1, 1)
            elif apu and local < release + 2:
                expected_drive = (1, 1, 0)
            else:
                expected_drive = (0, 0, 0)
        assert drive(dut) == expected_drive, (op, speed, tick, drive(dut), expected_drive)
        assert ((status >> 7) & 1) == expected_drive[2]
        if op == 2 and local >= sample:
            assert ((status >> 3) & 1) == bits[0]

    if op == 3:
        assert await read(dut, RDATA) == data
        assert await read(dut, CRC) == crc_byte(0x5A, data)
    elif op == 4:
        assert await read(dut, RDATA) == incoming
        assert await read(dut, CRC) == crc_byte(0x5A, incoming)
    else:
        assert await read(dut, CRC) == 0x5A
    assert (await read(dut, CMD)) == ((data << 8) | op)
    assert (await read(dut, INTF)) & 1


@cocotb.test()
async def bit_and_byte_timing(dut):
    await start(dut)
    await run_slots(dut, 2, 0, 0, 1, 0, 0)
    await run_slots(dut, 2, 1, 1, 1, 0, 0)
    await run_slots(dut, 3, 0xA5, 0, 1, 0, 0)
    await run_slots(dut, 3, 0x69, 1, 0, 0, 0)
    await run_slots(dut, 4, 0xC3, 0, 0, 0, 0x96)
    await run_slots(dut, 4, 0x55, 1, 1, 0, 0x3A)


@cocotb.test()
async def strong_pullup(dut):
    await start(dut)
    await run_slots(dut, 2, 1, 0, 1, 1, 0)
    assert await read(dut, CFG) == 6
    await write(dut, CMD, 7)
    assert drive(dut) == (1, 1, 1)
    assert await read(dut, CFG) == 6
    await cfg_write(dut, 6)
    assert drive(dut) == (1, 1, 1)
    await cfg_write(dut, 4)
    assert drive(dut) == (0, 0, 0)

    await run_slots(dut, 3, 0x80, 1, 0, 1, 0)
    assert drive(dut) == (1, 1, 1)
    await write(dut, CMD, 0x0102)
    assert drive(dut) == (0, 0, 0)
    assert await read(dut, CFG) == 1
    await write(dut, CTRL, 1)
    assert drive(dut) == (0, 0, 0)
    assert not ((await read(dut, STATUS)) & 1)


@cocotb.test()
async def triplet_results(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await cfg_write(dut, 0)
    await write(dut, CRC, 0x73)
    for ident, comp, direction in (
        (0, 0, 0), (0, 0, 1), (0, 1, 1),
        (1, 0, 0), (1, 1, 0), (1, 1, 1),
    ):
        result = direction if ident == 0 and comp == 0 else ident if comp == 0 else 1 if ident else 0
        await write(dut, CMD, (direction << 8) | 5)
        for tick in range(211):
            await FallingEdge(dut.PCLK)
            dut.PSEL.value = 0
            dut.PENABLE.value = 0
            dut.PADDR.value = STATUS
            slot = min(tick // 70, 2)
            local = tick - slot * 70
            level = 1
            if slot < 2 and (ident if slot == 0 else comp) == 0 and 1 <= local <= 17:
                level = 0
            dut.ow_i.value = level
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            status = int(dut.PRDATA.value)
            if tick == 210:
                assert not (status & 1)
                assert drive(dut) == (0, 0, 0)
            else:
                assert status & 1
                release = 60 if slot == 2 and result == 0 else 6
                expected = (1, 0, 0) if local < release else (0, 0, 0)
                assert drive(dut) == expected, (tick, expected, drive(dut))
            if tick >= 15:
                assert ((status >> 3) & 1) == ident
            if tick >= 85:
                assert ((status >> 4) & 1) == comp
                assert ((status >> 5) & 1) == result
        assert await read(dut, CRC) == 0x73


@cocotb.test()
async def reset_timing_and_detection(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    for speed, mode in ((0, "none"), (0, "presence"), (1, "short"), (1, "presence")):
        await cfg_write(dut, speed | 4)
        await write(dut, INTF, 0x7FF)
        await write(dut, CMD, 0xAA01)
        g = 10 if speed else 0
        h = 280 if speed else 480
        si = 3 if speed else 8
        presence = 34 if speed else 70
        end = g + h + presence + (160 if speed else 410)
        release = g + h
        short_check = release + si
        presence_check = release + presence
        emode = "short" if speed else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
        if emode == "short":
            end = short_check
        for tick in range(end + 1):
            await FallingEdge(dut.PCLK)
            dut.PSEL.value = 0
            dut.PENABLE.value = 0
            dut.PADDR.value = STATUS
            external = 1
            if mode == "short" and tick >= release - 5:
                external = 0
            if mode == "presence" and short_check + 5 <= tick <= presence_check + 5:
                external = 0
            dut.ow_i.value = external
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            status = int(dut.PRDATA.value)
            if g <= tick < release:
                expected = (1, 0, 0)
            elif release <= tick < release + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert drive(dut) == expected, (speed, mode, tick, drive(dut))
            assert bool(status & 1) == (tick != end)
            if tick >= short_check:
                assert bool(status & 4) == (emode == "short")
            if tick >= presence_check and emode != "short":
                assert bool(status & 2) == (emode == "presence")
        await FallingEdge(dut.PCLK)
        dut.ow_i.value = 1
        dut.PSEL.value = 0
        await idle_cycles(dut, 8)
        flags = await read(dut, INTF)
        assert flags & 1
        assert bool(flags & 2) == (emode == "presence")
        assert bool(flags & 4) == (emode == "short")


@cocotb.test()
async def recovery_and_abort(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x0400)
    await FallingEdge(dut.PCLK)
    dut.ow_i.value = 0
    dut.PSEL.value = 0
    await idle_cycles(dut, 8)
    assert not ((await read(dut, STATUS)) & 0x40)
    await write(dut, CMD, 0x0102)
    for check in range(5):
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = STATUS
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        assert drive(dut) == (0, 0, 0)
        if check < 4:
            assert status & 1
            assert status & 0x10000
        else:
            assert not (status & 1)
            assert not (status & 0x10000)
    await idle_cycles(dut, 2)
    assert (await read(dut, INTF)) & 0x9 == 0x9

    await FallingEdge(dut.PCLK)
    dut.ow_i.value = 1
    await idle_cycles(dut, 8)
    await write(dut, INTF, 0x7FF)
    await write(dut, DIV, 0x0003)
    await write(dut, TXDATA, 0x42)
    await cfg_write(dut, 6)
    await write(dut, CMD, 0x0002)
    assert (await read(dut, STATUS)) & 1
    await write(dut, CMD, 0x0102)
    await write(dut, CFG, 0xF0)
    await write(dut, BCNT, 0x77)
    assert await read(dut, BCNT) == 0
    assert (await read(dut, INTF)) & 0x80
    await write(dut, CTRL, 1)
    assert drive(dut) == (0, 0, 0)
    assert await read(dut, CFG) == 4
    status = await read(dut, STATUS)
    assert not (status & 1)
    assert ((status >> 8) & 7) == 0
    flags = await read(dut, INTF)
    assert flags & 0x40
    assert not (flags & 1)


@cocotb.test()
async def block_fifos_and_stalls(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await cfg_write(dut, 0)
    await write(dut, CRC, 0)
    data = (0xA5, 0x00, 0xFF, 0x3C)
    for byte in data:
        await write(dut, TXDATA, byte)
    await write(dut, BCNT, 4)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    assert await read(dut, BCNT) == 0
    status = await read(dut, STATUS)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    crc = 0
    for byte in data:
        crc = crc_byte(crc, byte)
    assert await read(dut, CRC) == crc
    assert await read(dut, RDATA) == data[-1]

    await write(dut, TXDATA, 0x55)
    await write(dut, BCNT, 1)
    await write(dut, INTF, 0x7FF)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    assert await read(dut, BCNT) == 1
    assert (await read(dut, INTF)) & 0x21 == 0x21
    for byte in data:
        assert await read(dut, RXDATA) == byte
    assert ((await read(dut, STATUS) >> 12) & 7) == 0
    assert await read(dut, RXDATA) == 0
    assert (await read(dut, INTF)) & 0x200

    await write(dut, INTF, 0x7FF)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    assert (await read(dut, INTF)) & 0x11 == 0x11
    assert await read(dut, BCNT) == 1

    await cfg_write(dut, 8)
    await write(dut, INTF, 0x7FF)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await idle_cycles(dut, 10)
    status = await read(dut, STATUS)
    assert status & 1
    assert status & 0x20000
    assert drive(dut) == (0, 0, 0)
    await write(dut, TXDATA, 0x96)
    await wait_idle(dut)
    assert await read(dut, BCNT) == 0
    assert await read(dut, RXDATA) == 0x96
    assert not ((await read(dut, INTF)) & 0x10)
