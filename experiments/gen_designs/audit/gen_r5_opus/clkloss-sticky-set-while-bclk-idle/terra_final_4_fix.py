import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from random import Random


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
    for _ in range(4):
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
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    setup = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    assert value == setup
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def bit_edge(dut, fs, data=0):
    # All bit-clock edges are offset from PCLK rising edges.
    await FallingEdge(dut.PCLK)
    await Timer(2, unit="ns")
    dut.fs_i.value = fs
    dut.sd_i.value = data
    await Timer(30, unit="ns")
    dut.bclk_i.value = 1
    await Timer(30, unit="ns")
    dut.bclk_i.value = 0
    await Timer(1, unit="ns")


async def pulse_frame(dut, length=8):
    for _ in range(length - 1):
        await bit_edge(dut, 0)
    await bit_edge(dut, 1)


@cocotb.test()
async def registers_fifo_and_interrupts(dut):
    await start(dut)
    defaults = {
        0x2C: 1,  # AUDIT FIX: read RIS first, before default CLKTO=32 expires with bclk idle
        0x00: 0x2000,
        0x04: 0,
        0x08: 0x0F0F0102,
        0x0C: 0x1F,
        0x10: 0x0303,
        0x14: 0,
        0x18: 0x0404,
        0x1C: 0,
        0x20: 0,
        0x24: 0,
        0x28: 0,
        0x30: 0,
        0x34: 0,
        0x38: 0x49325331,
    }
    for addr, expected in defaults.items():
        assert await read(dut, addr) == expected, hex(addr)

    # Disable the clock-loss detector while the bit clock is stopped.
    await write(dut, 0x00, 0)
    rng = Random(38177)
    registers = [
        (0x00, 0x0000FF03),
        (0x08, 0x1F1F077F),
        (0x0C, 0x000000FF),
        (0x14, 0xFFFFFFFF),
        (0x18, 0x00000F0F),
        (0x30, 0x000003FF),
    ]
    for addr, mask in registers:
        for _ in range(5):
            value = rng.getrandbits(32)
            if addr == 0x00:
                # Keep EN and the timeout off for subsequent register tests.
                value &= ~0xFF01
            await write(dut, addr, value)
            assert await read(dut, addr) == (value & mask), hex(addr)
            alias = 0xA5A00000 | addr | 3
            assert await read(dut, alias) == (value & mask), hex(addr)

    for addr in (0x3C, 0x40, 0x100, 0xFFC):
        await write(dut, addr, 0xFFFFFFFF)
        assert await read(dut, addr) == 0
    await write(dut, 0x38, 0)
    assert await read(dut, 0x38) == 0x49325331
    assert await read(dut, 0x04) == 0
    assert await read(dut, 0x24) == 0

    # Format registers are protected by EN, independently of engine state.
    await write(dut, 0x08, 0x12340513)
    await write(dut, 0x0C, 0x55)
    await write(dut, 0x14, 0x89ABCDEF)
    fmt = await read(dut, 0x08)
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 0xFFFFFFFF)
    await write(dut, 0x0C, 0)
    await write(dut, 0x14, 0)
    assert await read(dut, 0x08) == fmt
    assert await read(dut, 0x0C) == 0x55
    assert await read(dut, 0x14) == 0x89ABCDEF
    await write(dut, 0x00, 0)

    # FIFO acceptance, overflow, live interrupt thresholds, and W1C.
    await write(dut, 0x18, 0x0404)
    await write(dut, 0x30, 0x203)
    await write(dut, 0x2C, 0x3FC)
    for i in range(8):
        await write(dut, 0x24, 0x10000000 + i)
        assert (await read(dut, 0x20) & 0xF) == i + 1
        ris = await read(dut, 0x2C)
        assert (ris & 1) == (1 if i + 1 <= 4 else 0)
    await write(dut, 0x24, 0xDEADBEEF)
    assert await read(dut, 0x20) == 8
    assert (await read(dut, 0x2C) & 0x200) != 0
    assert (await read(dut, 0x34) & 0x200) != 0
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x2C, 0x203)
    assert (await read(dut, 0x2C) & 0x200) == 0

    await write(dut, 0x18, 0x000F)
    assert (await read(dut, 0x2C) & 3) == 3
    await write(dut, 0x2C, 3)
    assert (await read(dut, 0x2C) & 3) == 3
    await write(dut, 0x18, 0x0F00)
    assert (await read(dut, 0x2C) & 3) == 0
    await write(dut, 0x04, 1)
    assert await read(dut, 0x20) == 0
    assert (await read(dut, 0x2C) & 3) == 1
    assert await read(dut, 0x28) == 0

    # PRDATA is gated by PSEL, regardless of the selected address.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PADDR.value = 0x38
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def slot_update_and_soft_reset(dut):
    await start(dut)
    await write(dut, 0x00, 0)
    await write(dut, 0x10, 0xA55A)
    assert await read(dut, 0x10) == 0xA55A
    assert (await read(dut, 0x1C) & 0x1000) != 0
    await write(dut, 0x10, 0x1234)
    assert await read(dut, 0x10) == 0xA55A

    for _ in range(10):
        await bit_edge(dut, 0)
    assert (await read(dut, 0x1C) & 0x1000) == 0
    await write(dut, 0x10, 0x1234)
    assert await read(dut, 0x10) == 0x1234
    assert (await read(dut, 0x1C) & 0x1000) != 0

    await write(dut, 0x08, 0x03120133)
    await write(dut, 0x0C, 0x45)
    await write(dut, 0x14, 0xCAFEBABE)
    await write(dut, 0x18, 0x0201)
    await write(dut, 0x30, 0x3FF)
    await write(dut, 0x24, 0x12345678)
    await write(dut, 0x00, 0x00000203)
    await write(dut, 0x04, 4)
    assert await read(dut, 0x00) == 0x202
    assert await read(dut, 0x08) == (0x03120133 & 0x1F1F077F)
    assert await read(dut, 0x0C) == 0x45
    assert await read(dut, 0x10) == 0x1234
    assert await read(dut, 0x14) == 0xCAFEBABE
    assert await read(dut, 0x18) == 0x0201
    assert await read(dut, 0x30) == 0x3FF
    assert await read(dut, 0x20) == 0
    assert (await read(dut, 0x1C) & 0x1FFF) == 0
    assert (await read(dut, 0x2C) & 0xFC) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0


@cocotb.test()
async def clock_loss_timing(dut):
    await start(dut)
    await write(dut, 0x00, 0x0300)

    # Select STATUS continuously, then timestamp the transition in the
    # middle of a PCLK cycle.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1C
    await Timer(2, unit="ns")
    dut.bclk_i.value = 1
    for k in range(1, 9):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        lost = (int(dut.PRDATA.value) >> 13) & 1
        if 3 <= k <= 6:
            assert lost == 0, k
        if k >= 7:
            assert lost == 1, k

    await FallingEdge(dut.PCLK)
    await Timer(2, unit="ns")
    dut.bclk_i.value = 0
    for k in range(1, 5):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        lost = (int(dut.PRDATA.value) >> 13) & 1
        assert lost == (1 if k < 3 else 0), k

    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert (await read(dut, 0x2C) & 0x100) != 0
    await write(dut, 0x00, 0)
    await write(dut, 0x2C, 0x100)
    assert (await read(dut, 0x1C) & 0x2000) == 0
    assert (await read(dut, 0x2C) & 0x100) == 0


@cocotb.test()
async def frame_sync_state_machine(dut):
    await start(dut)
    await write(dut, 0x00, 0)
    # TDM pulse sync, one slot, D=1, eight-bit frame.
    await write(dut, 0x08, 0x07070003)
    await write(dut, 0x0C, 7)
    await write(dut, 0x10, 0)
    for _ in range(10):
        await bit_edge(dut, 0)
    await write(dut, 0x00, 1)
    for _ in range(8):
        await bit_edge(dut, 0)
    assert (await read(dut, 0x1C) & 3) == 1

    await bit_edge(dut, 1)
    assert (await read(dut, 0x1C) & 3) == 2
    await pulse_frame(dut)
    status = await read(dut, 0x1C)
    assert (status & 7) == 7
    assert (await read(dut, 0x2C) & 0x80) != 0

    # An early pulse leaves RUN for LOCK.
    await bit_edge(dut, 0)
    await bit_edge(dut, 1)
    assert (await read(dut, 0x1C) & 7) == 2
    assert (await read(dut, 0x2C) & 0x10) != 0
    await pulse_frame(dut)
    assert (await read(dut, 0x1C) & 7) == 7

    # A missing sync starts flywheel; an on-time sync clears it.
    for _ in range(8):
        await bit_edge(dut, 0)
    status = await read(dut, 0x1C)
    assert (status & 0xF) == 0xF
    assert (await read(dut, 0x2C) & 0x40) != 0
    await pulse_frame(dut)
    assert (await read(dut, 0x1C) & 0xF) == 7

    # A pulse off the expected edge during flywheel is late.
    for _ in range(8):
        await bit_edge(dut, 0)
    await bit_edge(dut, 1)
    assert (await read(dut, 0x1C) & 0xF) == 2
    assert (await read(dut, 0x2C) & 0x20) != 0
    await pulse_frame(dut)
    assert (await read(dut, 0x1C) & 7) == 7

    for _ in range(16):
        await bit_edge(dut, 0)
    assert (await read(dut, 0x1C) & 0xF) == 1
    await write(dut, 0x2C, 0xF0)
    assert (await read(dut, 0x2C) & 0xF0) == 0


@cocotb.test()
async def tdm_serial_and_receive_fifo(dut):
    await start(dut)
    await write(dut, 0x00, 0)
    # Two eight-bit slots in a 16-bit frame, MSB first, D=1.
    await write(dut, 0x08, 0x07070103)
    await write(dut, 0x0C, 15)
    await write(dut, 0x14, 0x96)
    await write(dut, 0x10, 0x0303)
    await write(dut, 0x18, 0x0800)
    await write(dut, 0x00, 1)

    await FallingEdge(dut.PCLK)
    await Timer(2, unit="ns")

    # n is the frame bit sampled at the next rising edge. The sync on
    # bit 15 identifies the following bit as frame bit zero.
    for n in range(210):
        pos = n % 16
        word = 0xA6 if pos < 8 else 0x39
        bit = (word >> (7 - (pos % 8))) & 1
        dut.fs_i.value = 1 if pos == 15 else 0
        dut.sd_i.value = bit
        await Timer(29 if n else 30, unit="ns")
        dut.bclk_i.value = 1
        await Timer(30, unit="ns")
        dut.bclk_i.value = 0
        await Timer(1, unit="ns")
        if n >= 70:
            next_pos = (n + 1) % 16
            expected = (0x96 >> (7 - (next_pos % 8))) & 1
            assert int(dut.sd_oe.value) == 1, n
            assert int(dut.sd_o.value) == expected, n

    # The clock is now stopped. Allow all bit-to-PCLK crossings to settle.
    for _ in range(5):
        await FallingEdge(dut.PCLK)
    status = await read(dut, 0x1C)
    assert (status & 7) == 7
    assert (status & 0x10) != 0
    assert (status & 0x100) != 0
    assert await read(dut, 0x20) == 0x0800
    ris = await read(dut, 0x2C)
    assert (ris & 0x8C) == 0x8C
    assert (ris & 0x70) == 0

    # Reads pop exactly once, and preserve the order of committed slots.
    for i in range(8):
        assert await read(dut, 0x28) == (0xA6 if i % 2 == 0 else 0x39)
        assert ((await read(dut, 0x20) >> 8) & 0xF) == 7 - i
    assert await read(dut, 0x28) == 0
    await write(dut, 0x04, 2)
    assert await read(dut, 0x20) == 0
