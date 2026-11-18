import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly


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
    for _ in range(3):
        await FallingEdge(dut.PCLK)
        await RisingEdge(dut.PCLK)
        await ReadOnly()
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def step(dut, addr=4, write=None, read=False, ow=None,
               sel=None, enable=None):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PWRITE.value = int(write is not None)
    dut.PWDATA.value = 0 if write is None else write
    dut.PSEL.value = int(write is not None or read) if sel is None else sel
    dut.PENABLE.value = int(write is not None or read) if enable is None else enable
    if ow is not None:
        dut.ow_i.value = ow
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return (int(dut.PRDATA.value), int(dut.ow_oe.value),
            int(dut.ow_o.value), int(dut.spu_o.value),
            int(dut.IRQ.value))


async def write(dut, addr, value):
    return await step(dut, addr, write=value)


async def peek(dut, addr):
    return (await step(dut, addr))[0]


async def cfg(dut, value):
    await write(dut, 8, value | ((value ^ 15) << 4))


def crc_step(crc, bit):
    return (crc >> 1) ^ (0x8C if ((crc ^ bit) & 1) else 0)


async def idle_edges(dut, count, ow=None):
    for _ in range(count):
        await step(dut, ow=ow)


@cocotb.test()
async def registers_and_fifo(dut):
    await start(dut)
    defaults = {
        0x00: 0, 0x04: 0x10, 0x08: 0, 0x0C: 0,
        0x10: 0, 0x14: 3, 0x18: 0, 0x1C: 0,
        0x20: 255, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0x4F574D31,
    }
    for addr, value in defaults.items():
        assert await peek(dut, addr) == value

    for addr, mask in [(0x10, 0x1FFF), (0x14, 0xFF), (0x18, 0xFF),
                       (0x1C, 0xF), (0x20, 0xFF), (0x24, 0x1F)]:
        for value in [0xFFFFFFFF, 0xA55A1234, 0, 0x13579BDF]:
            await write(dut, addr, value)
            assert await peek(dut, addr) == value & mask

    await write(dut, 0x28, 0xFFFFFCFF)
    assert await peek(dut, 0x28) == 0x77
    await write(dut, 0x28, 0)

    # Address aliases, including ignored upper and lower address bits.
    await write(dut, 0x12340017, 0xA6)
    assert await peek(dut, 0x14) == 0xA6
    assert await peek(dut, 0xFFFF003F) == 0x4F574D31
    for addr in [0x40, 0x7C, 0x80, 0xFC]:
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0

    # No access without both select and enable.
    await step(dut, 0x14, write=0x22, sel=1, enable=0)
    await step(dut, 0x14, write=0x33, sel=0, enable=1)
    assert await peek(dut, 0x14) == 0xA6
    for addr in [4, 0x30, 0x34, 0x3C]:
        await write(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, 0x3C) == 0x4F574D31

    for value in range(16):
        await cfg(dut, value & 7)
        assert await peek(dut, 8) == (value & 7)
    await write(dut, 8, 0x00)
    assert await peek(dut, 8) == 7
    assert (await peek(dut, 0x0C)) & (1 << 6)
    await write(dut, 0x0C, 0x1FFF)
    await cfg(dut, 0)

    for i, value in enumerate([0x11, 0x22, 0x33, 0x44, 0x55]):
        await write(dut, 0x2C, value)
        status = await peek(dut, 4)
        assert ((status >> 12) & 7) == min(i + 1, 4)
    assert (await peek(dut, 0x0C)) & (1 << 7)
    await write(dut, 0x28, 0x100)
    assert ((await peek(dut, 4)) >> 12) & 7 == 0
    assert await peek(dut, 0x2C) == 0

    # Merely selecting RXDATA must not pop or signal underflow.
    await write(dut, 0x0C, 0x1FFF)
    assert await peek(dut, 0x30) == 0
    assert not ((await peek(dut, 0x0C)) & (1 << 9))
    await step(dut, 0x30, read=True)
    assert (await peek(dut, 0x0C)) & (1 << 9)

    # Threshold flags are level-generated, strict, and set wins over clear.
    await write(dut, 0x28, 5)
    await write(dut, 0x0C, 0x1FFF)
    assert (await peek(dut, 0x0C)) & (1 << 10)
    await write(dut, 0x28, 0)
    await write(dut, 0x0C, 0x1FFF)
    assert await peek(dut, 0x0C) == 0

    # IRQ is registered from the pre-edge flag and enable values.
    await write(dut, 0x10, 1 << 9)
    r = await step(dut, 0x30, read=True)
    assert r[4] == 0
    r = await step(dut, 0x0C)
    assert r[0] & (1 << 9)
    assert r[4] == 1
    r = await write(dut, 0x0C, 1 << 9)
    assert r[4] == 1
    r = await step(dut)
    assert r[4] == 0


@cocotb.test()
async def input_filter_and_timeout(dut):
    await start(dut)
    for length in [0, 1, 3, 15]:
        await write(dut, 0x1C, length)
        await idle_edges(dut, 20, ow=1)
        for i in range(length + 3):
            status = (await step(dut, ow=0))[0]
            assert ((status >> 4) & 1) == int(i < length + 2)
        for i in range(length + 3):
            status = (await step(dut, ow=1))[0]
            assert ((status >> 4) & 1) == int(i >= length + 2)

    await write(dut, 0x1C, 0)
    await write(dut, 0x14, 0)
    await write(dut, 0x20, 2)
    await idle_edges(dut, 6, ow=0)
    r = await write(dut, 0, 0x0102)
    # F is low at acceptance: recovery begins without a pulldown.
    assert r[1:3] == (0, 1)
    status = await peek(dut, 4)
    assert status & 3 == 3
    status = (await step(dut))[0]
    assert status & 3 == 3
    status = (await step(dut))[0]
    assert status & 3 == 0
    assert (status >> 20) & 7 == 0
    flags = await peek(dut, 0x0C)
    assert flags & (1 << 3)
    assert not (flags & 1)
    await idle_edges(dut, 8, ow=1)


@cocotb.test()
async def bit_timing_and_pullups(dut):
    await start(dut)
    await write(dut, 0x14, 0)
    await write(dut, 0x18, 0)
    rsr = 0
    for od in [0, 1]:
        for bit in [0, 1]:
            for apu in [0, 1]:
                await cfg(dut, od | (apu << 1))
                await write(dut, 0x0C, 0x1FFF)
                r = await write(dut, 0, (bit << 8) | 2)
                assert r[1:3] == (1, 0)
                low = (30 if od else 60) if bit == 0 else (4 if od else 6)
                length = ((40 if od else 70) if bit == 0
                          else (36 if od else 70))
                sample = 8 if od else 15
                expected_bit = bit
                for t in range(1, length + 1):
                    addr = 0x34 if t == sample else 4
                    r = await step(dut, addr)
                    if t == sample:
                        rsr = (rsr >> 1) | (expected_bit << 7)
                        assert r[0] == rsr
                    if t < length:
                        if t < low:
                            assert r[1:3] == (1, 0)
                        elif apu and t == low + 4:
                            assert r[1:3] == (1, 1)
                        else:
                            assert r[1:3] == (0, 1)
                    else:
                        assert r[1:3] == (0, 1)
                        assert not (r[0] & 1)
                        assert ((r[0] >> 20) & 7) == 1
                        assert ((r[0] >> 7) & 1) == expected_bit
                flags = await peek(dut, 0x0C)
                assert flags & 1

    # Armed strong pullup turns on only at normal completion.
    await cfg(dut, 5)
    await write(dut, 0, 0x0102)
    for _ in range(35):
        r = await step(dut)
        assert r[3] == 0
    r = await step(dut)
    assert r[3] == 1 and r[1:3] == (0, 1)
    assert r[0] & 8
    assert await peek(dut, 8) == 5
    await cfg(dut, 1)
    assert int(dut.spu_o.value) == 0
    assert await peek(dut, 8) == 1

    # Forced low follows the idle/busy state.
    await cfg(dut, 9)
    assert int(dut.ow_oe.value) == 1 and int(dut.ow_o.value) == 0
    # Wait for the master's forced-low level to pass through the filter.
    await idle_edges(dut, 6)
    r = await write(dut, 0, 0x0102)
    assert r[1:3] == (0, 1)  # recovery wait, not forced low while busy
    await write(dut, 0, 0xA)
    assert int(dut.ow_oe.value) == 1 and int(dut.ow_o.value) == 0
    await cfg(dut, 0)


async def run_byte(dut, kind, sent, received, rsr, crc, last=True):
    # The first slot has already started, at overdrive speed with D=0.
    for slot in range(8):
        if kind == "write":
            bit = (sent >> slot) & 1
            low = 4 if bit else 30
            length = 34 if bit else 40
            sample_bit = bit
        else:
            bit = (sent >> slot) & 1 if kind == "block" else 1
            low = 4 if bit else 30
            length = 36 if bit else 40
            sample_bit = (received >> slot) & 1
            if not bit:
                sample_bit = 0

        for t in range(1, length + 1):
            if kind == "write":
                ow = 1
            else:
                ow = 0 if not sample_bit and t <= 8 else 1
            addr = 0x38 if t == 8 else (0x34 if t == 9 else 4)
            r = await step(dut, addr, ow=ow)
            if t == 8:
                crc = crc_step(crc, sample_bit)
                rsr = (rsr >> 1) | (sample_bit << 7)
                assert r[0] == crc
            if t == 9:
                assert r[0] == rsr
            if t < length:
                assert r[1:3] == ((1, 0) if t < low else (0, 1))
            elif slot < 7:
                # The next request starts immediately on this end edge.
                assert r[1:3] == (1, 0)
                assert ((r[0] >> 20) & 7) == slot + 1
            elif last:
                assert r[1:3] == (0, 1)
                assert not (r[0] & 1)
                assert ((r[0] >> 20) & 7) == 0
    return rsr, crc


@cocotb.test()
async def bytes_crc_fifo_and_block(dut):
    await start(dut)
    await cfg(dut, 1)
    await write(dut, 0x18, 0)
    rsr = 0
    crc = 0

    for value in [0x00, 0xFF, 0xA5, 0x69]:
        r = await write(dut, 0, (value << 8) | 3)
        assert r[1:3] == (1, 0)
        rsr, crc = await run_byte(dut, "write", value, value, rsr, crc)
        assert await peek(dut, 0x38) == crc
        assert ((await peek(dut, 4)) >> 16) & 7 == 0

    values = [0xA5, 0x00, 0xFF, 0x3C, 0x96]
    for i, value in enumerate(values):
        r = await write(dut, 0, 4)
        assert r[1:3] == (1, 0)
        rsr, crc = await run_byte(dut, "read", 0xFF, value, rsr, crc)
        assert ((await peek(dut, 4)) >> 16) & 7 == min(i + 1, 4)
    assert (await peek(dut, 0x0C)) & (1 << 8)
    for i, value in enumerate(values[:4]):
        assert await peek(dut, 0x30) == value
        await step(dut, 0x30, read=True)
        assert ((await peek(dut, 4)) >> 16) & 7 == 3 - i
    assert await peek(dut, 0x30) == 0

    await write(dut, 0x38, 0x1234)
    assert await peek(dut, 0x38) == 0
    crc = 0

    # Empty TX FIFO causes a stall; a push is observed on the next edge.
    await write(dut, 0x0C, 0x1FFF)
    await write(dut, 0x24, 1)
    r = await write(dut, 0, 6)
    assert r[1:3] == (0, 1)
    status = await peek(dut, 4)
    assert status & 5 == 5
    assert (await peek(dut, 0x0C)) & (1 << 12)
    r = await write(dut, 0x2C, 0xA5)
    assert r[1:3] == (0, 1)
    r = await step(dut)
    assert r[1:3] == (1, 0)
    assert not (r[0] & 4)
    assert ((r[0] >> 12) & 7) == 0
    rsr, crc = await run_byte(dut, "block", 0xA5, 0xA5, rsr, crc)
    assert await peek(dut, 0x24) == 0
    assert await peek(dut, 0x30) == 0xA5
    assert await peek(dut, 0x38) == crc


@cocotb.test()
async def reset_waveforms(dut):
    await start(dut)
    await write(dut, 0x14, 0)
    await write(dut, 0x18, 1)  # AUDIT FIX: DIVOD=1 (2 cycles/tick); with D=0 the own release reaches F only at the OD short sample edge
    for od in [0, 1]:
        await cfg(dut, od)
        await idle_edges(dut, 8, ow=1)
        await write(dut, 0x0C, 0x1FFF)
        r = await write(dut, 0, 1)
        assert r[1:3] == ((0, 1) if od else (1, 0))
        on = 10 if od else 0
        release = 290 if od else 480
        short = 293 if od else 488
        presence = 324 if od else 550
        end = 484 if od else 960
        for t in range(1, end + 1):
            # Presence starts after the short check and ends after its sample.
            ow = 0 if short + 5 <= t <= presence + 2 else 1
            if od:
                await step(dut, ow=ow)  # AUDIT FIX: extra edge per tick, checks stay at tick-end edges
            r = await step(dut, ow=ow)
            assert r[1:3] == ((1, 0) if on <= t < release else (0, 1))
            if t == short:
                assert not (r[0] & (1 << 6))
            if t == presence:
                assert r[0] & (1 << 5)
            if t < end:
                assert r[0] & 1
            else:
                assert not (r[0] & 1)
        flags = await peek(dut, 0x0C)
        assert flags & 3 == 3
        assert not (flags & 4)

        # A persistent low is a short and ends the reset early.
        await idle_edges(dut, 8, ow=0)
        await write(dut, 0x0C, 0x1FFF)
        await write(dut, 0, 1)
        for t in range(1, short + 1):
            if od:
                await step(dut, ow=0)  # AUDIT FIX: extra edge per tick
            r = await step(dut, ow=0)
            if t < short:
                assert r[0] & 1
            else:
                assert not (r[0] & 1)
                assert r[0] & (1 << 6)
                assert not (r[0] & (1 << 5))
        flags = await peek(dut, 0x0C)
        assert flags & 5 == 5
        assert not (flags & 2)
        await idle_edges(dut, 8, ow=1)


@cocotb.test()
async def triplet_abort_and_rejections(dut):
    await start(dut)
    await cfg(dut, 1)
    await write(dut, 0x18, 0)
    for first, second, arg in [(0, 0, 0), (0, 0, 1), (0, 1, 1),
                               (1, 0, 0), (1, 1, 0)]:
        direction = 1 if first else (0 if second else arg)
        await idle_edges(dut, 8, ow=1)
        r = await write(dut, 0, (arg << 8) | 5)
        assert r[1:3] == (1, 0)
        for slot, sample_bit in enumerate([first, second, direction]):
            low = 4 if slot < 2 or direction else 30
            length = 36 if slot < 2 else (34 if direction else 40)
            for t in range(1, length + 1):
                ow = 0 if slot < 2 and not sample_bit and t <= 8 else 1
                r = await step(dut, ow=ow)
                if t < length:
                    assert r[1:3] == ((1, 0) if t < low else (0, 1))
                if t == 8 and slot == 0:
                    assert ((r[0] >> 7) & 1) == first
                if t == 8 and slot == 1:
                    assert ((r[0] >> 8) & 1) == second
                    assert ((r[0] >> 9) & 1) == direction
                if t == length and slot < 2:
                    assert r[1:3] == (1, 0)
        assert not (r[0] & 1)
        assert ((r[0] >> 20) & 7) == 3
        assert await peek(dut, 0x38) == 0

    await write(dut, 0x0C, 0x1FFF)
    old = await peek(dut, 0)
    for op in [0, 7, 8, 9, 11, 12, 13, 14, 15, 6]:
        await write(dut, 0, 0xAB00 | op)
        assert await peek(dut, 0) == old
        assert (await peek(dut, 0x0C)) & (1 << 5)

    await write(dut, 0x0C, 0x1FFF)
    await cfg(dut, 5)
    await write(dut, 0, 0x0003)
    await write(dut, 8, 0xF0)
    assert (await peek(dut, 0x0C)) & (1 << 6)
    await write(dut, 0, 0x0102)
    assert (await peek(dut, 0x0C)) & (1 << 5)
    r = await write(dut, 0, 0x5A0A)
    assert r[1:4] == (0, 1, 0)
    assert await peek(dut, 0) == 0x5A0A
    assert not (await peek(dut, 8) & 4)
    assert not (await peek(dut, 4) & 7)
    assert (await peek(dut, 0x0C)) & (1 << 4)
