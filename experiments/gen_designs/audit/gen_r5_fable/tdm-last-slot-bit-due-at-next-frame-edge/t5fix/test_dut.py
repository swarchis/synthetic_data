import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, ReadOnly, Timer


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def reset_again(dut):
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    await ClockCycles(dut.PCLK, 3)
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
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def bit_step(dut, fs=0, sd=0):
    """One bclk rising edge. Return the outputs presented before that edge."""
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    dut.fs_i.value = fs
    dut.sd_i.value = sd
    await Timer(1, unit="ns")
    oe = int(dut.sd_oe.value)
    out = int(dut.sd_o.value)
    if not oe:
        assert out == 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    return oe, out


async def idle_bits(dut, count, fs=0):
    for _ in range(count):
        await bit_step(dut, fs, 0)


@cocotb.test()
async def registers_and_locking(dut):
    await start(dut)

    defaults = {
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
    for addr in defaults:
        assert await peek(dut, addr) == defaults[addr], hex(addr)

    # Reads are combinational and address bits outside [11:2] are ignored.
    await write(dut, 0x1015, 0xA56C39F0)
    for addr in (0x14, 0x15, 0x16, 0x17, 0x1014, 0xFFFFF017):
        assert await peek(dut, addr) == 0xA56C39F0

    await write(dut, 0x04, 0xFFFFFFFF)
    await write(dut, 0x08, 0xFFFFFFFF)
    await write(dut, 0x20, 0xF0F00E0D)
    await write(dut, 0x2C, 0x123456AB)
    await write(dut, 0x30, 0xFFFFF955)
    assert await read(dut, 0x04) == 0xF
    assert await read(dut, 0x08) == 0x071F1FFF
    assert await read(dut, 0x20) == 0xE0D
    assert await read(dut, 0x2C) == 0xAB
    assert await read(dut, 0x30) == 0x155

    # Writes to read-only and unmapped registers must not alter state.
    await write(dut, 0x24, 0xFFFFFFFF)
    await write(dut, 0x44, 0xFFFFFFFF)
    assert await read(dut, 0x24) == 0x2020
    assert await read(dut, 0x44) == 0

    await write(dut, 0x00, 1)
    await write(dut, 0x04, 0)
    await write(dut, 0x08, 0)
    assert await read(dut, 0x04) == 0xF
    assert await read(dut, 0x08) == 0x071F1FFF

    await idle_bits(dut, 8)
    assert (await read(dut, 0x28)) & 1
    await write(dut, 0x00, 0)
    # ACT is stranded high while bclk is stopped, so the registers remain locked.
    await write(dut, 0x04, 2)
    assert await read(dut, 0x04) == 0xF
    await idle_bits(dut, 5)
    assert ((await read(dut, 0x28)) & 1) == 0
    await write(dut, 0x04, 2)
    assert await read(dut, 0x04) == 2


@cocotb.test()
async def fifo_interrupts_and_flush(dut):
    await start(dut)
    assert await read(dut, 0x34) == 1

    await write(dut, 0x30, 0x7FF)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x3C, 1)
    assert (await read(dut, 0x34)) & 1  # level set wins

    for i in range(8):
        await write(dut, 0x18, 0x12340000 + i)
        stat = await read(dut, 0x24)
        assert (stat & 0xF) == i + 1
        assert ((stat >> 4) & 1) == (1 if i == 7 else 0)
        assert ((stat >> 5) & 1) == 0

    await write(dut, 0x18, 0xDEADBEEF)
    assert (await read(dut, 0x24)) & 0x1F == 0x18
    assert (await read(dut, 0x34)) & (1 << 4)
    assert await read(dut, 0x1C) == 0
    assert (await read(dut, 0x34)) & (1 << 5)

    # With nonempty TX and empty RX the sticky bits can be cleared.
    await write(dut, 0x3C, 0x7FF)
    assert await read(dut, 0x34) == 0
    assert await read(dut, 0x38) == 0
    assert int(dut.IRQ.value) == 0

    # Thresholds are stored even on a flush request. TX flush waits for bclk.
    await write(dut, 0x20, 0x10102)
    assert await read(dut, 0x20) == 0x102
    assert (await read(dut, 0x28)) & (1 << 12)
    assert (await read(dut, 0x24)) & 0xF == 8
    await idle_bits(dut, 8)
    assert ((await read(dut, 0x28)) & (1 << 12)) == 0
    assert (await read(dut, 0x24)) == 0x2020
    assert (await read(dut, 0x34)) & 1
    assert int(dut.IRQ.value) == 1

    # RX threshold zero is also a level condition, even on an empty FIFO.
    await write(dut, 0x20, 0)
    await write(dut, 0x3C, 3)
    assert (await read(dut, 0x34)) & 3 == 3
    await write(dut, 0x30, 0)
    assert await read(dut, 0x38) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def mask_handshake_and_soft_reset(dut):
    await start(dut)
    await write(dut, 0x0C, 0xA5)
    await write(dut, 0x10, 0x5A)
    status = await read(dut, 0x28)
    assert status & 0x300 == 0x300
    assert await read(dut, 0x0C) == 0xA5
    assert await read(dut, 0x10) == 0x5A

    # Further writes while stopped and busy are ignored.
    await write(dut, 0x0C, 0x12)
    await write(dut, 0x10, 0x34)
    assert await read(dut, 0x0C) == 0xA5
    assert await read(dut, 0x10) == 0x5A
    await idle_bits(dut, 10)
    status = await read(dut, 0x28)
    assert status & 0xF00 == 0
    assert (status >> 16) & 0xFF == 0xA5
    assert (status >> 24) & 0xFF == 0x5A
    assert (status & 0x80) == 0

    await write(dut, 0x04, 0xD)
    await write(dut, 0x08, 0x0207131F)
    await write(dut, 0x14, 0x87654321)
    await write(dut, 0x20, 0x305)
    await write(dut, 0x2C, 0x77)
    await write(dut, 0x30, 0x456)
    await write(dut, 0x18, 0xCAFEBABE)
    await write(dut, 0x00, 1)
    await idle_bits(dut, 5)
    assert (await read(dut, 0x28)) & 1

    # Wrong key does not reset.
    await write(dut, 0x40, 0xA4)
    assert (await read(dut, 0x00)) & 1
    assert (await read(dut, 0x24)) & 0xF == 1

    # High bits of the key are ignored. Clock remains stopped.
    await write(dut, 0x40, 0x123456A5)
    assert await read(dut, 0x00) == 0
    assert await read(dut, 0x0C) == 3
    assert await read(dut, 0x10) == 3
    assert await read(dut, 0x24) == 0x2020
    assert await read(dut, 0x28) == 0x03030080
    assert await read(dut, 0x04) == 0xD
    assert await read(dut, 0x08) == 0x0207131F
    assert await read(dut, 0x14) == 0x87654321
    assert await read(dut, 0x20) == 0x305
    assert await read(dut, 0x2C) == 0x77
    assert await read(dut, 0x30) == 0x456
    assert int(dut.sd_oe.value) == 0
    assert int(dut.sd_o.value) == 0
    await idle_bits(dut, 5)
    assert ((await read(dut, 0x28)) & 0x80) == 0


@cocotb.test()
async def clock_loss_timing(dut):
    await start(dut)
    await write(dut, 0x2C, 3)
    await write(dut, 0x30, 1 << 10)
    await write(dut, 0x00, 2)

    # CDEN changed at the preceding write edge. With a stationary low bclk,
    # the following four PCLK edges see CNT values 0, 1, 2, and 3.
    dut.PADDR.value = 0x28
    for n in range(4):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        lost = (int(dut.PRDATA.value) >> 13) & 1
        assert lost == (1 if n == 3 else 0)
        assert int(dut.IRQ.value) == (1 if n == 3 else 0)
        await FallingEdge(dut.PCLK)

    assert (await read(dut, 0x34)) & (1 << 10)
    await write(dut, 0x3C, 1 << 10)
    assert ((await read(dut, 0x34)) & (1 << 10)) == 0
    assert int(dut.IRQ.value) == 0
    assert (await read(dut, 0x28)) & (1 << 13)

    await write(dut, 0x00, 0)
    assert ((await read(dut, 0x28)) & (1 << 13)) == 0


@cocotb.test()
async def frame_sync_events(dut):
    await start(dut)
    # TDM, delay 1, frame length 8. Disable both masks before enabling.
    await write(dut, 0x04, 5)
    await write(dut, 0x08, 0x00070707)
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0)
    await idle_bits(dut, 10)
    await write(dut, 0x00, 1)
    await idle_bits(dut, 6)
    await write(dut, 0x3C, 0x7FF)

    await bit_step(dut, 1)
    assert (await read(dut, 0x34)) & (1 << 9)
    assert ((await read(dut, 0x28)) >> 1) & 3 == 1
    await write(dut, 0x3C, 0x7FF)

    await idle_bits(dut, 3)
    await bit_step(dut, 1)
    ris = await read(dut, 0x34)
    assert ris & (1 << 6)
    assert ris & (1 << 9)
    assert (ris & ((1 << 7) | (1 << 8))) == 0
    await write(dut, 0x3C, 0x7FF)

    await idle_bits(dut, 7)
    assert ((await read(dut, 0x34)) & (1 << 7)) == 0
    await bit_step(dut, 0)
    assert (await read(dut, 0x34)) & (1 << 7)
    assert ((await read(dut, 0x28)) >> 1) & 3 == 2
    await idle_bits(dut, 8)
    assert (await read(dut, 0x34)) & (1 << 8)
    assert ((await read(dut, 0x28)) >> 1) & 3 == 0

    # Re-lock from SEARCH is not early.
    await write(dut, 0x3C, 0x7FF)
    await bit_step(dut, 1)
    ris = await read(dut, 0x34)
    assert ris & (1 << 9)
    assert (ris & (1 << 6)) == 0
    assert ((await read(dut, 0x28)) >> 1) & 3 == 1


@cocotb.test()
async def tdm_serial_words(dut):
    await start(dut)
    for case in range(4):
        if case:
            await reset_again(dut)

        lsb = case & 1
        dw = 5 if case < 2 else 12
        effective = min(dw, 8)
        fmt = 5 | (lsb << 3)
        frame = 15 | (7 << 8) | ((dw - 1) << 16) | (1 << 24)
        await write(dut, 0x04, fmt)
        await write(dut, 0x08, frame)

        tx = [0x13, 0xA6, 0x5B, 0xE1, 0x97, 0x3C]
        rx = [0x0D, 0xC2, 0x35, 0x8B, 0x71, 0xF4]
        for word in tx:
            await write(dut, 0x18, word)

        await idle_bits(dut, 8)
        await write(dut, 0x00, 1)
        await idle_bits(dut, 6)

        for frame_num in range(3):
            for index in range(16):
                fs = 1 if index == 0 else 0
                serial_in = 0
                # AUDIT FIX: data bit 15 (last bit of slot 1) is due at index 16 = index 0 of the next frame (spec 292).
                src_frame, bitnum = (frame_num, index - 1) if index >= 1 else (frame_num - 1, 15)
                if src_frame >= 0:
                    slot = bitnum // 8
                    j = bitnum % 8
                    if j < effective:
                        shift = j if lsb else effective - 1 - j
                        serial_in = (rx[2 * src_frame + slot] >> shift) & 1

                oe, out = await bit_step(dut, fs, serial_in)
                if index >= 1:
                    bitnum = index - 1
                    slot = bitnum // 8
                    j = bitnum % 8
                    expected = 0
                    if j < effective:
                        shift = j if lsb else effective - 1 - j
                        expected = (tx[2 * frame_num + slot] >> shift) & 1
                    assert oe == 1, (case, frame_num, index)
                    assert out == expected, (case, frame_num, index)

        # Stop the port before reading: no more serial FIFO activity occurs.
        # AUDIT FIX: the late edge (index 16 of the last frame) carries data bit 15 of the last frame (spec 292).
        j = 15 % 8
        lastbit = (rx[5] >> (j if lsb else effective - 1 - j)) & 1 if j < effective else 0
        await bit_step(dut, 0, lastbit)
        await write(dut, 0x00, 0)
        await idle_bits(dut, 5)
        stat = await read(dut, 0x24)
        assert (stat & 0xF) == 0
        assert ((stat >> 8) & 0xF) == 6

        mask = (1 << effective) - 1
        for i in range(6):
            stat = await read(dut, 0x24)
            assert ((stat >> 8) & 0xF) == 6 - i
            assert ((stat >> 16) & 7) == (i % 2)
            # A combinational observation must not pop the FIFO.
            assert await peek(dut, 0x1C) == (rx[i] & mask)
            assert await peek(dut, 0x1C) == (rx[i] & mask)
            assert await read(dut, 0x1C) == (rx[i] & mask)

        assert await peek(dut, 0x1C) == 0
        assert ((await read(dut, 0x24)) >> 8) & 0xF == 0
