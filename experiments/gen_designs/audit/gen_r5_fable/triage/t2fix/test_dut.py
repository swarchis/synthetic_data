import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer


async def start(dut):
    dut.PCLK.value = 0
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
    await Timer(22, unit="ns")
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
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def bit_step(dut, fs=0, data=0):
    # Both bclk levels last at least two PCLK periods. Neither bclk edge
    # coincides with a PCLK rising edge.
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    dut.fs_i.value = fs
    dut.sd_i.value = data
    await Timer(1, unit="ns")
    out = (int(dut.sd_oe.value), int(dut.sd_o.value))
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    return out


async def bits(dut, count, fs=0):
    for unused in range(count):
        await bit_step(dut, fs, 0)


@cocotb.test()
async def registers_fifo_and_interrupts(dut):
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
    assert await peek(dut, 0x34) == 1
    assert int(dut.IRQ.value) == 0

    # Reserved bits and address aliases.
    await write(dut, 0x1005, 0xFFFFFFFF)
    assert await peek(dut, 0x07) == 0xF
    await write(dut, 0x1008, 0xFFFFFFFF)
    assert await peek(dut, 0x0B) == 0x071F1FFF
    await write(dut, 0x14, 0xA59C37E2)
    assert await peek(dut, 0x1017) == 0xA59C37E2
    await write(dut, 0x2C, 0x123456A7)
    assert await peek(dut, 0x2C) == 0xA7
    await write(dut, 0x20, 0xFFFF0F0F)
    assert await peek(dut, 0x20) == 0xF0F
    await write(dut, 0x20, 0x100)
    await write(dut, 0x44, 0xFFFFFFFF)
    await write(dut, 0x24, 0)
    assert await peek(dut, 0x44) == 0
    assert await peek(dut, 0x24) == 0x2020

    # With bclk stopped, the first mask request stays busy and the second
    # write must be ignored.
    await write(dut, 0x0C, 0xA5)
    await write(dut, 0x0C, 0x5A)
    assert await peek(dut, 0x0C) == 0xA5
    assert (await peek(dut, 0x28)) & 0x100
    await write(dut, 0x10, 0x96)
    await write(dut, 0x10, 0x69)
    assert await peek(dut, 0x10) == 0x96
    assert (await peek(dut, 0x28)) & 0x200

    # TX FIFO capacity, overflow, sticky interrupts, and threshold levels.
    for i in range(8):
        await write(dut, 0x18, 0x10203040 + i)
        stat = await peek(dut, 0x24)
        assert (stat & 0x3F) == ((i + 1) | (0x10 if i == 7 else 0))
    await write(dut, 0x18, 0xDEADBEEF)
    assert (await peek(dut, 0x24)) & 0x3F == 0x18
    assert (await peek(dut, 0x34)) & 0x10
    await write(dut, 0x30, 0x10)
    assert await peek(dut, 0x38) == 0x10
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x3C, 0x10)
    assert (await peek(dut, 0x34)) & 0x10 == 0
    assert int(dut.IRQ.value) == 0

    assert await read(dut, 0x1C) == 0
    assert (await peek(dut, 0x34)) & 0x20
    await write(dut, 0x3C, 0x20)
    assert (await peek(dut, 0x34)) & 0x20 == 0

    await write(dut, 0x3C, 1)
    assert (await peek(dut, 0x34)) & 1 == 0
    await write(dut, 0x20, 0x108)
    await write(dut, 0x3C, 1)
    assert (await peek(dut, 0x34)) & 1
    await write(dut, 0x20, 0)
    await write(dut, 0x3C, 2)
    assert (await peek(dut, 0x34)) & 2

    # A TX flush is pending until bclk returns.
    await write(dut, 0x20, 0x10100)
    assert (await peek(dut, 0x28)) & 0x1000
    assert (await peek(dut, 0x24)) & 0xF == 8
    await bits(dut, 9)
    stat = await peek(dut, 0x24)
    status = await peek(dut, 0x28)
    assert stat & 0x3F == 0x20
    assert status & 0x1380 == 0
    assert (status >> 16) & 0xFF == 0xA5
    assert (status >> 24) & 0xFF == 0x96
    assert await peek(dut, 0x20) == 0x100


@cocotb.test()
async def enable_lock_and_soft_reset(dut):
    await start(dut)
    await bits(dut, 6)
    assert (await peek(dut, 0x28)) & 0x80 == 0

    await write(dut, 0x04, 5)
    await write(dut, 0x08, 0x01040713)
    await write(dut, 0x14, 0xCAFEBABE)
    await write(dut, 0x20, 0x709)
    await write(dut, 0x2C, 0x42)
    await write(dut, 0x30, 0x5A5)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 0xA)
    assert await peek(dut, 0x04) == 5
    await bits(dut, 5)
    assert (await peek(dut, 0x28)) & 1

    # EN is cleared in PCLK, but ACT remains set while bclk is stopped.
    await write(dut, 0x00, 0)
    await write(dut, 0x08, 0)
    assert await peek(dut, 0x08) == 0x01040713
    await bits(dut, 5)
    assert (await peek(dut, 0x28)) & 1 == 0
    await write(dut, 0x04, 9)
    assert await peek(dut, 0x04) == 9

    await write(dut, 0x0C, 0x55)
    await write(dut, 0x10, 0xAA)
    await bits(dut, 6)
    await write(dut, 0x18, 0x12345678)
    await write(dut, 0x00, 1)
    await bits(dut, 4)
    await write(dut, 0x40, 0xA4)
    assert await peek(dut, 0x00) == 1
    assert (await peek(dut, 0x24)) & 0xF == 1

    # The upper 24 bits of the soft-reset key are ignored.
    await write(dut, 0x40, 0x123400A5)
    assert await peek(dut, 0x00) == 0
    assert await peek(dut, 0x0C) == 3
    assert await peek(dut, 0x10) == 3
    assert await peek(dut, 0x24) == 0x2020
    assert await peek(dut, 0x28) == 0x03030080
    assert await peek(dut, 0x04) == 9
    assert await peek(dut, 0x08) == 0x01040713
    assert await peek(dut, 0x14) == 0xCAFEBABE
    assert await peek(dut, 0x20) == 0x709
    assert await peek(dut, 0x2C) == 0x42
    assert await peek(dut, 0x30) == 0x5A5
    assert int(dut.sd_oe.value) == 0
    assert int(dut.sd_o.value) == 0
    await bits(dut, 5)
    assert (await peek(dut, 0x28)) & 0x80 == 0


@cocotb.test()
async def clock_loss(dut):
    await start(dut)
    await write(dut, 0x2C, 3)
    await write(dut, 0x30, 0x400)
    await write(dut, 0x00, 2)

    # The write edge itself used the old CDEN=0. With a stopped-low bclk,
    # timeout 3 reports on the fourth subsequent PCLK edge.
    dut.PADDR.value = 0x28
    for i in range(1, 5):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        assert ((status >> 13) & 1) == (1 if i == 4 else 0)
        if i != 4:
            await FallingEdge(dut.PCLK)

    assert await peek(dut, 0x34) & 0x400
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x3C, 0x400)
    assert (await peek(dut, 0x34)) & 0x400 == 0
    assert (await peek(dut, 0x28)) & 0x2000
    await write(dut, 0x00, 0)
    assert (await peek(dut, 0x28)) & 0x2000 == 0
    await write(dut, 0x00, 2)
    # AUDIT FIX: CDEN=0 just before the write edge P (rule 1), so with TIMEOUT 3 LOST sets at the 4th PCLK edge after P
    # (spec 358-362), as this test itself checks at lines 251-258. peek samples after P+1; wait until after P+4.
    assert (await peek(dut, 0x34)) & 0x400 == 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, 0x34)) & 0x400


async def serial_case(dut, lsb, dw):
    await start(dut)
    flen = 20
    slotw = 8
    effective = min(dw, slotw)
    fmt = 5 | (8 if lsb else 0)
    frame = (flen - 1) | ((slotw - 1) << 8) | ((dw - 1) << 16) | (1 << 24)
    await write(dut, 0x04, fmt)
    await write(dut, 0x08, frame)

    tx = [0x15, 0x0B, 0x1C, 0x03, 0x12, 0x0D]
    rx = [0x06, 0x19, 0x0D, 0x12, 0x1B, 0x04]
    if dw > 8:
        tx = [0xA5, 0x39, 0xC2, 0x71, 0x86, 0x5B]
        rx = [0x36, 0xC9, 0x2D, 0x92, 0xDB, 0x44]
    for word in tx:
        await write(dut, 0x18, word)
    await bits(dut, 6)
    await write(dut, 0x00, 1)
    await bits(dut, 6)

    for frame_num in range(3):
        for index in range(flen):
            fs = 1 if index == 0 else 0
            data = 0
            if 1 <= index <= 16:
                n = index - 1
                slot = n // slotw
                j = n % slotw
                if j < effective:
                    shift = j if lsb else effective - 1 - j
                    data = (rx[2 * frame_num + slot] >> shift) & 1
            oe, out = await bit_step(dut, fs, data)
            if 1 <= index <= 16:
                n = index - 1
                slot = n // slotw
                j = n % slotw
                expected = 0
                if j < effective:
                    shift = j if lsb else effective - 1 - j
                    expected = (tx[2 * frame_num + slot] >> shift) & 1
                assert (oe, out) == (1, expected), (frame_num, index, oe, out)
            elif index >= 17:
                assert (oe, out) == (0, 0), (frame_num, index, oe, out)

    stat = await peek(dut, 0x24)
    assert stat & 0x3F == 0x20
    assert (stat >> 8) & 0xF == 6
    assert (await peek(dut, 0x34)) & (0x04 | 0x08 | 0x40 | 0x80 | 0x100) == 0

    for i in range(6):
        stat = await peek(dut, 0x24)
        assert (stat >> 8) & 0xF == 6 - i
        assert (stat >> 16) & 7 == i % 2
        # Combinational reads without an APB access do not pop.
        assert await peek(dut, 0x1C) == rx[i]
        assert await peek(dut, 0x1C) == rx[i]
        assert await read(dut, 0x1C) == rx[i]
    assert await peek(dut, 0x24) == 0x2020
    assert await peek(dut, 0x1C) == 0


@cocotb.test()
async def tdm_msb_serial(dut):
    await serial_case(dut, False, 5)


@cocotb.test()
async def tdm_lsb_width_clipped(dut):
    await serial_case(dut, True, 12)


@cocotb.test()
async def frame_sync_events(dut):
    await start(dut)
    await write(dut, 0x04, 5)
    await write(dut, 0x08, 7 | (3 << 8) | (3 << 16))
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0)
    await bits(dut, 8)
    await write(dut, 0x00, 1)
    await bits(dut, 6)
    await write(dut, 0x3C, 0x7FF)

    await bit_step(dut, 1)
    await bits(dut, 3)
    assert (await peek(dut, 0x34)) & 0x200
    assert (await peek(dut, 0x34)) & 0x1C0 == 0

    # A new start after four bit clocks is early for FLEN=8.
    await bit_step(dut, 1)
    await bits(dut, 1)
    assert (await peek(dut, 0x34)) & 0x40
    await write(dut, 0x3C, 0x3C0)

    # Seven more edges reach the late edge, eight after the start.
    await bits(dut, 7)
    assert (await peek(dut, 0x34)) & 0x80
    assert ((await peek(dut, 0x28)) >> 1) & 3 == 2

    # Nothing advances while bclk is stopped.
    await write(dut, 0x3C, 0x100)
    for unused in range(5):
        assert (await peek(dut, 0x34)) & 0x100 == 0

    await bits(dut, 8)
    assert (await peek(dut, 0x34)) & 0x100
    assert ((await peek(dut, 0x28)) >> 1) & 3 == 0
    await bit_step(dut, 1)
    await bits(dut, 1)
    assert ((await peek(dut, 0x28)) >> 1) & 3 == 1
    assert (await peek(dut, 0x34)) & 0x200
    assert int(dut.sd_oe.value) == 0
