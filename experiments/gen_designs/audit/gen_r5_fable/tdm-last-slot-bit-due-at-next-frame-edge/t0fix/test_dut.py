import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


async def start(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    dut.PRESETn.value = 0
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await Timer(32, unit="ns")
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def reset_again(dut):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    dut.PRESETn.value = 0
    await Timer(32, unit="ns")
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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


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
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = addr
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def bit_cycle(dut, fs=0, sd=0):
    # Data is established while bclk is low. Both bclk levels last at
    # least three PCLK periods, and bclk edges occur at PCLK falling edges.
    await FallingEdge(dut.PCLK)
    dut.fs_i.value = fs
    dut.sd_i.value = sd
    for unused in range(3):
        await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    for unused in range(3):
        await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    await Timer(1, unit="ns")
    oe = int(dut.sd_oe.value)
    data = int(dut.sd_o.value)
    if not oe:
        assert data == 0
    return oe, data


async def run_bits(dut, count, fs=0):
    for unused in range(count):
        await bit_cycle(dut, fs, 0)


@cocotb.test()
async def registers_and_fifo_interrupts(dut):
    await start(dut)

    expected = {
        0x00: 0,
        0x04: 4,
        0x08: 0x010F1F3F,
        0x0C: 3,
        0x10: 3,
        0x14: 0,
        0x18: 0,
        0x1C: 0,
        0x20: 0x100,
        0x24: 0x2020,
        0x28: 0x03030080,
        0x2C: 0x20,
        0x30: 0,
        0x38: 0,
        0x3C: 0,
        0x40: 0,
        0x44: 0,
        0xFFC: 0,
    }
    for addr, value in expected.items():
        assert await peek(dut, addr) == value, hex(addr)
    assert await peek(dut, 0x34) == 1
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x04, 0xFFFFFFFF)
    await write(dut, 0x08, 0xFFFFFFFF)
    await write(dut, 0x14, 0x89ABCDEF)
    await write(dut, 0x2C, 0x123456A7)
    assert await peek(dut, 0x1007) == 0xF
    assert await peek(dut, 0x200A) == 0x071F1FFF
    assert await peek(dut, 0x1017) == 0x89ABCDEF
    assert await peek(dut, 0x2F) == 0xA7

    # EN alone locks the format registers, even with the bit clock stopped.
    await write(dut, 0x00, 0xFFFFFFF9)
    assert await peek(dut, 0x00) == 1
    await write(dut, 0x04, 0)
    await write(dut, 0x08, 0)
    assert await peek(dut, 0x04) == 0xF
    assert await peek(dut, 0x08) == 0x071F1FFF
    await write(dut, 0x00, 0)
    await write(dut, 0x04, 4)
    await write(dut, 0x08, 0x010F1F3F)
    assert await peek(dut, 0x04) == 4
    assert await peek(dut, 0x08) == 0x010F1F3F

    # Unmapped and read-only writes do not change state.
    await write(dut, 0x24, 0xFFFFFFFF)
    await write(dut, 0x28, 0)
    await write(dut, 0x44, 0xFFFFFFFF)
    assert await peek(dut, 0x24) == 0x2020
    assert await peek(dut, 0x28) == 0x03030080
    assert await peek(dut, 0x44) == 0

    # Fill the stopped-clock TX FIFO and check full, overflow, and sticky
    # interrupt behavior. RXDATA peeks have no side effect.
    for k in range(8):
        await write(dut, 0x18, 0x12340000 + k)
        stat = await peek(dut, 0x24)
        assert (stat & 0x3F) == (k + 1 if k < 7 else 0x18)
    await write(dut, 0x18, 0xDEADBEEF)
    assert (await peek(dut, 0x24) & 0x3F) == 0x18
    assert (await peek(dut, 0x34) & 0x10) != 0
    assert await peek(dut, 0x1C) == 0
    assert (await peek(dut, 0x34) & 0x20) == 0
    assert await read(dut, 0x1C) == 0
    assert (await peek(dut, 0x34) & 0x20) != 0

    await write(dut, 0x30, 0xFFFFF830)
    assert await peek(dut, 0x30) == 0x30
    assert await peek(dut, 0x38) == 0x30
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x3C, 0x30)
    assert (await peek(dut, 0x34) & 0x30) == 0
    assert await peek(dut, 0x38) == 0
    assert int(dut.IRQ.value) == 0

    # Level interrupts are sticky, and setting wins over clearing.
    await write(dut, 0x20, 0x00000008)
    await write(dut, 0x3C, 0x7FF)
    assert (await peek(dut, 0x34) & 3) == 3
    await write(dut, 0x20, 0x00000100)
    await write(dut, 0x3C, 0x7FF)
    assert (await peek(dut, 0x34) & 3) == 0
    assert await peek(dut, 0x20) == 0x100


@cocotb.test()
async def stopped_clock_handshakes_and_soft_reset(dut):
    await start(dut)
    await write(dut, 0x0C, 0xA5)
    await write(dut, 0x10, 0x5A)
    assert await peek(dut, 0x0C) == 0xA5
    assert await peek(dut, 0x10) == 0x5A
    assert (await peek(dut, 0x28) & 0x300) == 0x300
    await write(dut, 0x0C, 0x12)
    await write(dut, 0x10, 0x34)
    assert await peek(dut, 0x0C) == 0xA5
    assert await peek(dut, 0x10) == 0x5A

    for word in (0x11111111, 0x22222222, 0x33333333):
        await write(dut, 0x18, word)
    await write(dut, 0x20, 0x00010305)
    assert await peek(dut, 0x20) == 0x305
    assert (await peek(dut, 0x28) & 0x1000) != 0
    assert (await peek(dut, 0x24) & 0xF) == 3

    await run_bits(dut, 10)
    status = await peek(dut, 0x28)
    assert (status & 0x1F80) == 0
    assert (status >> 16) == 0x5AA5
    assert (await peek(dut, 0x24) & 0x3F) == 0x20

    # Preserve configuration and interrupts through a software reset.
    await write(dut, 0x04, 0xD)
    await write(dut, 0x08, 0x0204071F)
    await write(dut, 0x14, 0xA5C39E71)
    await write(dut, 0x2C, 0x55)
    await write(dut, 0x30, 0x7FF)
    await write(dut, 0x00, 1)
    await write(dut, 0x18, 0xCAFEBABE)
    await write(dut, 0x0C, 0xF0)
    await write(dut, 0x40, 0xA4)
    assert await peek(dut, 0x00) == 1
    assert (await peek(dut, 0x24) & 0xF) == 1

    # Observe the cycle between P0 and P1 explicitly.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x40
    dut.PWDATA.value = 0x123400A5
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    await ReadOnly()
    assert int(dut.PRDATA.value) == 1
    assert int(dut.sd_oe.value) == 0
    assert int(dut.sd_o.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0

    assert await peek(dut, 0x0C) == 3
    assert await peek(dut, 0x10) == 3
    assert await peek(dut, 0x24) == 0x2020
    assert await peek(dut, 0x28) == 0x03030080
    assert await peek(dut, 0x04) == 0xD
    assert await peek(dut, 0x08) == 0x0204071F
    assert await peek(dut, 0x14) == 0xA5C39E71
    assert await peek(dut, 0x20) == 0x305
    assert await peek(dut, 0x2C) == 0x55
    assert await peek(dut, 0x30) == 0x7FF
    await run_bits(dut, 5)
    assert (await peek(dut, 0x28) & 0x80) == 0


@cocotb.test()
async def clock_loss_and_interrupts(dut):
    await start(dut)
    await write(dut, 0x2C, 3)
    await write(dut, 0x30, 0x400)
    await write(dut, 0x00, 2)

    # The CTRL write edge still used the old CDEN. With a stationary low
    # clock and TIMEOUT=3, loss is reported on the fourth subsequent edge.
    for cycle in range(4):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = 0x28
        await ReadOnly()
        lost = (int(dut.PRDATA.value) >> 13) & 1
        assert lost == (1 if cycle == 3 else 0)

    assert (await peek(dut, 0x34) & 0x400) != 0
    assert await peek(dut, 0x38) == 0x400
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x3C, 0x400)
    assert (await peek(dut, 0x34) & 0x400) == 0
    assert (await peek(dut, 0x28) & 0x2000) != 0

    # A sampled edge clears LOST; stopping again produces a new event.
    await bit_cycle(dut)
    await run_bits(dut, 2)
    for unused in range(8):
        await RisingEdge(dut.PCLK)
    assert (await peek(dut, 0x34) & 0x400) != 0
    await write(dut, 0x00, 0)
    assert (await peek(dut, 0x28) & 0x2000) == 0


@cocotb.test()
async def frame_sync_events(dut):
    await start(dut)
    await write(dut, 0x04, 5)  # TDM, rising frame sync, delay one
    await write(dut, 0x08, 7)  # FLEN=8
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0)
    await run_bits(dut, 10)
    await write(dut, 0x00, 1)
    await run_bits(dut, 5)
    await write(dut, 0x3C, 0x7FF)

    await bit_cycle(dut, 1)
    assert (await peek(dut, 0x34) & 0x3C0) == 0x200
    await bit_cycle(dut, 0)
    await bit_cycle(dut, 1)  # Early start
    assert (await peek(dut, 0x34) & 0x3C0) == 0x240
    await write(dut, 0x3C, 0x3C0)
    await run_bits(dut, 8, 0)
    assert (await peek(dut, 0x34) & 0x3C0) == 0x080
    assert (await peek(dut, 0x28) & 6) == 4
    await write(dut, 0x3C, 0x3C0)
    await run_bits(dut, 8, 0)
    assert (await peek(dut, 0x34) & 0x3C0) == 0x100
    assert (await peek(dut, 0x28) & 6) == 0
    await write(dut, 0x3C, 0x3C0)
    await bit_cycle(dut, 1)  # Re-lock, not early
    assert (await peek(dut, 0x34) & 0x3C0) == 0x200
    assert (await peek(dut, 0x28) & 6) == 2


@cocotb.test()
async def tdm_transmit_and_receive(dut):
    await start(dut)

    # Each case has two eight-bit slots in a 16-bit frame. The second case
    # exercises LSB-first ordering and DW larger than the slot width.
    cases = [
        (5, 5, [0x15, 0x0B, 0x1C, 0x03, 0x12, 0x0D],
         [0x09, 0x16, 0x01, 0x1B, 0x0E, 0x13]),
        (13, 11, [0xA5, 0x3C, 0x81, 0x7E, 0xD2, 0x49],
         [0x69, 0xC3, 0x07, 0xB8, 0x5A, 0xE1]),
    ]

    first = True
    for fmt, width, txwords, rxwords in cases:
        if not first:
            await reset_again(dut)
        first = False
        frame = 15 | (7 << 8) | ((width - 1) << 16) | (1 << 24)
        await write(dut, 0x04, fmt)
        await write(dut, 0x08, frame)
        for word in txwords:
            await write(dut, 0x18, word)
        await run_bits(dut, 8)
        await write(dut, 0x00, 1)
        await run_bits(dut, 5)
        assert (await peek(dut, 0x28) & 1) == 1

        effective = min(width, 8)
        lsb = (fmt >> 3) & 1
        for frame_no in range(3):
            for index in range(16):
                # DELAY=1: at index i, bit i-1 is received. The falling
                # edge after index i presents transmit bit i.
                incoming = 0
                # AUDIT FIX: data bit 15 (last bit of slot 1) is due at index 16 = index 0 of the next frame (spec 292).
                src_frame, n = (frame_no, index - 1) if index >= 1 else (frame_no - 1, 15)
                if src_frame >= 0:
                    slot = n // 8
                    j = n % 8
                    if j < effective:
                        pos = j if lsb else effective - 1 - j
                        incoming = (rxwords[2 * src_frame + slot] >> pos) & 1
                oe, data = await bit_cycle(dut, 1 if index == 0 else 0, incoming)
                slot = index // 8
                j = index % 8
                expected_bit = 0
                if j < effective:
                    pos = j if lsb else effective - 1 - j
                    expected_bit = (txwords[2 * frame_no + slot] >> pos) & 1
                assert oe == 1, (frame_no, index, oe)
                assert data == expected_bit, (frame_no, index, data, expected_bit)

        # AUDIT FIX: the late edge (index 16 of the last frame) carries data bit 15 of the last frame (spec 292).
        j = 15 % 8
        lastbit = (rxwords[5] >> (j if lsb else effective - 1 - j)) & 1 if j < effective else 0
        await bit_cycle(dut, 0, lastbit)
        await write(dut, 0x00, 0)
        await run_bits(dut, 5)
        assert (await peek(dut, 0x24) & 0x3F) == 0x20
        assert ((await peek(dut, 0x24) >> 8) & 0xF) == 6
        for k, word in enumerate(rxwords):
            stat = await peek(dut, 0x24)
            assert ((stat >> 8) & 0xF) == 6 - k
            assert ((stat >> 16) & 7) == (k & 1)
            assert await peek(dut, 0x1C) == word
            assert await peek(dut, 0x1C) == word
            assert await read(dut, 0x1C) == word
        assert await peek(dut, 0x1C) == 0
        assert await peek(dut, 0x24) == 0x2020
