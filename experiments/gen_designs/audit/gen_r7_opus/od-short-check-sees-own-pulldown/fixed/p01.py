import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly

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
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    for _ in range(3):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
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
    await ReadOnly()
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return value


async def idle_address(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr


async def edge(dut):
    await RisingEdge(dut.PCLK)
    await ReadOnly()


async def cycles(dut, count):
    for _ in range(count):
        await edge(dut)


def cfg_word(value):
    return value | (((~value) & 15) << 4)


def drive(dut):
    return (int(dut.ow_oe.value), int(dut.ow_o.value),
            int(dut.spu_o.value))


def crc_byte(crc, value):
    for bit in range(8):
        feedback = (crc & 1) ^ ((value >> bit) & 1)
        crc = (crc >> 1) ^ (0x8C if feedback else 0)
    return crc


async def wait_done(dut, limit=3000):
    for _ in range(limit):
        if not (await read(dut, STATUS) & 1):
            return
    assert False, "command did not finish"


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)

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

    # High address bits and the two low bits do not participate in decode.
    await write(dut, 0xA500000B, 0xFACE1234)
    assert await read(dut, DIV) == 0x1234
    await write(dut, LINE, 0xFFABFFF9)
    assert await read(dut, LINE) == 0xFF09
    await write(dut, 0x10040, 0xFFFFFFFF)
    assert await read(dut, DIV) == 0x1234

    await write(dut, CFG, 0xFFFF0000 | cfg_word(5))
    assert await read(dut, CFG) == 5
    await write(dut, CFG, 0x55)
    assert await read(dut, CFG) == 5
    assert await read(dut, INTF) & (1 << 7)

    await write(dut, BCNT, 0x123456A5)
    await write(dut, CRC, 0x123456C3)
    assert await read(dut, BCNT) == 0xA5
    assert await read(dut, CRC) == 0xC3
    await write(dut, STATUS, 0xFFFFFFFF)
    await write(dut, RDATA, 0xFFFFFFFF)
    assert await read(dut, RDATA) == 0

    for op in (0, 7, 8, 15):
        await write(dut, CMD, 0xABF0 | op)
        assert await read(dut, CMD) == 0
    await write(dut, BCNT, 0)
    await write(dut, CMD, 6)
    assert await read(dut, CMD) == 0

    # TX FIFO overflow, flush, and empty RX read.
    for value in (0x12, 0x34, 0x56, 0x78):
        await write(dut, TXDATA, value)
    assert (await read(dut, STATUS) >> 8) & 7 == 4
    await write(dut, TXDATA, 0x99)
    assert (await read(dut, STATUS) >> 8) & 7 == 4
    assert await read(dut, RXDATA) == 0
    flags = await read(dut, INTF)
    assert flags & (1 << 8)
    assert flags & (1 << 9)
    await write(dut, CTRL, 2)
    assert (await read(dut, STATUS) >> 8) & 7 == 0

    # Level flag TXE cannot be cleared while the FIFO is empty.
    await write(dut, INTF, 0xFFF)
    flags = await read(dut, INTF)
    assert flags == (1 << 11)
    await write(dut, INTE, 1 << 11)
    await idle_address(dut, STATUS)
    await edge(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, TXDATA, 0xA7)
    await write(dut, INTF, 1 << 11)
    await idle_address(dut, STATUS)
    await cycles(dut, 2)
    assert int(dut.IRQ.value) == 0
    assert not (await read(dut, INTF) & (1 << 11))


@cocotb.test()
async def filter_model(dut):
    await start(dut)
    # Track the two synchronizer flops and the programmable filter at idle.
    for filt in (0, 1, 3, 7, 15):
        await write(dut, LINE, (64 << 8) | filt)
        await idle_address(dut, STATUS)
        dut.ow_i.value = 1
        await cycles(dut, 25)
        assert (int(dut.PRDATA.value) >> 6) & 1 == 1
        first = 1
        second = 1
        filtered = 1
        count = 0
        state = 0x193 + filt
        for n in range(240):
            # A mix of single-edge glitches and long stable intervals.
            state = (state * 109 + 89) & 0xFFFF
            if n % 47 < 23:
                wire = (state >> 8) & 1
            else:
                wire = (n // 47) & 1
            await FallingEdge(dut.PCLK)
            dut.ow_i.value = wire
            old_first = first
            old_second = second
            first = wire
            second = old_first
            if old_second == filtered:
                count = 0
            elif count >= filt:
                filtered = old_second
                count = 0
            else:
                count += 1
            await edge(dut)
            actual = (int(dut.PRDATA.value) >> 6) & 1
            assert actual == filtered, (filt, n, actual, filtered)


@cocotb.test()
async def bit_slots_and_pullups(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)

    # Each command starts on the first edge after its access edge with DIV=0.
    for od, bit, apu, spu in (
        (0, 1, 0, 0), (0, 0, 1, 0),
        (1, 1, 1, 0), (1, 0, 0, 0),
        (0, 1, 1, 1), (1, 0, 0, 1),
    ):
        config = od | (spu << 1) | (apu << 2)
        await write(dut, CFG, cfg_word(config))
        await write(dut, CMD, (bit << 8) | 2)
        await idle_address(dut, STATUS)
        release = (4 if od else 6) if bit else (30 if od else 60)
        sample = 8 if od else 15
        end = (36 if od else 70) if bit else (40 if od else 70)
        for tick in range(end + 1):
            if tick:
                await FallingEdge(dut.PCLK)
            await edge(dut)
            if tick < release:
                expected = (1, 0, 0)
            elif spu:
                expected = (1, 1, 1)
            elif apu and tick < release + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert drive(dut) == expected, (od, bit, tick, drive(dut), expected)
            status = int(dut.PRDATA.value)
            assert (status & 1) == (tick < end)
            if tick >= sample:
                assert ((status >> 3) & 1) == bit
            assert ((status >> 7) & 1) == spu * (tick >= release)
        if spu:
            assert await read(dut, CFG) == config
            # An abort, even while idle, releases strong pullup and clears its arm.
            await write(dut, CTRL, 1)
            assert drive(dut) == (0, 0, 0)
            assert await read(dut, CFG) == (config & ~2)


@cocotb.test()
async def write_byte_timing_and_crc(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    for od, value, seed in ((0, 0xA6, 0x35), (1, 0x59, 0xC7)):
        await write(dut, CFG, cfg_word(od | 4))
        await write(dut, CRC, seed)
        await write(dut, CMD, (value << 8) | 3)
        await idle_address(dut, STATUS)
        tick = 0
        lengths = []
        for bit in range(8):
            one = (value >> bit) & 1
            lengths.append((34 if one else 40) if od else 70)
        total = sum(lengths)
        for position in range(total + 1):
            if position:
                await FallingEdge(dut.PCLK)
            await edge(dut)
            if position == total:
                expected = (0, 0, 0)
            else:
                base = 0
                index = 0
                while position >= base + lengths[index]:
                    base += lengths[index]
                    index += 1
                local = position - base
                one = (value >> index) & 1
                release = (4 if od else 6) if one else (30 if od else 60)
                if local < release:
                    expected = (1, 0, 0)
                elif local < release + 2:
                    expected = (1, 1, 0)
                else:
                    expected = (0, 0, 0)
            assert drive(dut) == expected, (od, value, position, drive(dut), expected)
            assert (int(dut.PRDATA.value) & 1) == (position < total)
            tick += 1
        assert await read(dut, RDATA) == value
        assert await read(dut, CRC) == crc_byte(seed, value)
        assert await read(dut, CMD) == ((value << 8) | 3)


@cocotb.test()
async def reset_waveforms(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)

    # No device, presence pulse, and persistent short, in both speeds.
    for od, mode in ((0, 0), (0, 1), (0, 2),
                     (1, 0), (1, 1), (1, 2)):
        await write(dut, CFG, cfg_word(od | 4))
        await write(dut, INTF, 0xFFF)
        await write(dut, CMD, 0xAB01)
        await idle_address(dut, STATUS)
        dut.ow_i.value = 1
        g = 10 if od else 0
        h = 280 if od else 480
        si = 3 if od else 8
        presence = 34 if od else 70
        j = 160 if od else 410
        release = g + h
        short_tick = release + si
        sample_tick = release + presence
        emode = 2 if od else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
        end = short_tick if emode == 2 else sample_tick + j
        for tick in range(end + 1):
            if tick:
                await FallingEdge(dut.PCLK)
            if mode == 2 and tick == release:
                dut.ow_i.value = 0
            if mode == 1 and tick == release + 10:
                dut.ow_i.value = 0
            if mode == 1 and tick == sample_tick + 10:
                dut.ow_i.value = 1
            await edge(dut)
            if g <= tick < release:
                expected = (1, 0, 0)
            elif release <= tick < release + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert drive(dut) == expected, (od, mode, tick)
            status = int(dut.PRDATA.value)
            assert (status & 1) == (tick < end)
            if tick >= short_tick:
                assert ((status >> 2) & 1) == (emode == 2)
            if emode != 2 and tick >= sample_tick:
                assert ((status >> 1) & 1) == (emode == 1)
        await FallingEdge(dut.PCLK)
        dut.ow_i.value = 1
        await edge(dut)
        flags = await read(dut, INTF)
        assert flags & 1
        assert bool(flags & 2) == (emode == 1)
        assert bool(flags & 4) == (emode == 2)


@cocotb.test()
async def recovery_rejection_and_abort(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x0300)
    await idle_address(dut, STATUS)
    dut.ow_i.value = 0
    await cycles(dut, 8)
    assert not (int(dut.PRDATA.value) & 0x40)

    await write(dut, INTF, 0xFFF)
    await write(dut, CMD, 0x0102)
    await idle_address(dut, STATUS)
    for check in range(4):
        if check:
            await FallingEdge(dut.PCLK)
        await edge(dut)
        status = int(dut.PRDATA.value)
        assert drive(dut) == (0, 0, 0)
        assert bool(status & 1) == (check < 3)
        assert bool(status & (1 << 16)) == (check < 3)
    await edge(dut)
    flags = await read(dut, INTF)
    assert flags & 1
    assert flags & (1 << 3)

    # Start a long command, reject CMD and CFG while busy, and abort it.
    await FallingEdge(dut.PCLK)
    dut.ow_i.value = 1
    await cycles(dut, 8)
    await write(dut, DIV, 0x0808)
    await write(dut, LINE, 0x4000)
    await write(dut, BCNT, 7)
    await write(dut, INTF, 0xFFF)
    await write(dut, CMD, 0x5A03)
    await write(dut, CMD, 0xFF04)
    await write(dut, CFG, cfg_word(1))
    await write(dut, BCNT, 99)
    assert await read(dut, CMD) == 0x5A03
    assert await read(dut, CFG) == 0
    assert await read(dut, BCNT) == 7
    assert await read(dut, INTF) & (1 << 7)
    assert await read(dut, STATUS) & 1
    await write(dut, CTRL, 1)
    assert drive(dut) == (0, 0, 0)
    assert not (await read(dut, STATUS) & 1)
    flags = await read(dut, INTF)
    assert flags & (1 << 6)
    assert not (flags & 1)


@cocotb.test()
async def block_fifo_and_crc(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0x3C)
    await write(dut, BCNT, 3)
    for value in (0x00, 0xFF, 0xA5):
        await write(dut, TXDATA, value)
    await write(dut, CMD, 6)
    await wait_done(dut)
    assert await read(dut, BCNT) == 0
    status = await read(dut, STATUS)
    assert (status >> 8) & 7 == 0
    assert (status >> 12) & 7 == 3
    expected_crc = 0x3C
    for value in (0x00, 0xFF, 0xA5):
        expected_crc = crc_byte(expected_crc, value)
    assert await read(dut, CRC) == expected_crc
    assert await read(dut, RDATA) == 0xA5
    for value in (0x00, 0xFF, 0xA5):
        assert await read(dut, RXDATA) == value
    assert (await read(dut, STATUS) >> 12) & 7 == 0

    # Empty TX without stall ends with TXUR and leaves the count unchanged.
    await write(dut, INTF, 0xFFF)
    await write(dut, BCNT, 2)
    await write(dut, CMD, 6)
    await wait_done(dut)
    assert await read(dut, BCNT) == 2
    flags = await read(dut, INTF)
    assert flags & 1
    assert flags & (1 << 4)

    # With stall enabled, a later APB push unblocks the transfer.
    await write(dut, CFG, cfg_word(8))
    await write(dut, INTF, 0xFFF)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await idle_address(dut, STATUS)
    await cycles(dut, 5)
    status = int(dut.PRDATA.value)
    assert status & 1
    assert status & (1 << 17)
    assert drive(dut) == (0, 0, 0)
    await write(dut, TXDATA, 0x96)
    await wait_done(dut)
    assert await read(dut, BCNT) == 0
    assert await read(dut, RXDATA) == 0x96
    assert not (await read(dut, INTF) & (1 << 4))
