import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10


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
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    await ClockCycles(dut.PCLK, 4)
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
    await ClockCycles(dut.PCLK, 4)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def apb_write(dut, addr, data):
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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def serial_bit(dut, fs, data):
    # Both inputs are established well before the bit-clock rising edge.
    await FallingEdge(dut.PCLK)
    dut.fs_i.value = fs
    dut.sd_i.value = data
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    await Timer(1, unit="ns")
    return int(dut.sd_oe.value), int(dut.sd_o.value)


@cocotb.test()
async def registers_and_fifo(dut):
    await start(dut)

    assert int(dut.PREADY.value) == 1
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0

    defaults = [
        (0x00, 0x00002000),
        (0x04, 0),
        (0x08, 0x0F0F0102),
        (0x0C, 0x1F),
        (0x10, 0x0303),
        (0x14, 0),
        (0x18, 0x0404),
        (0x20, 0),
        (0x24, 0),
        (0x28, 0),
        (0x2C, 1),
        (0x30, 0),
        (0x34, 0),
        (0x38, 0x49325331),
        (0x3C, 0),
        (0xFFC, 0),
    ]
    # Disable the timeout before the stopped bit clock can become lost.
    assert await apb_read(dut, 0x00) == 0x2000
    await apb_write(dut, 0x00, 0)
    for addr, value in defaults:
        if addr == 0x00:
            value = 0
        assert await apb_read(dut, addr) == value, ("reset", addr, value)

    # High address bits and low byte-address bits do not participate in decode.
    assert await apb_read(dut, 0xABCD003B) == 0x49325331
    await apb_write(dut, 0x1234501B, 0xFFFFFFFF)
    assert await apb_read(dut, 0x18) == 0x0F0F
    await apb_write(dut, 0x08, 0xFFFFFFFF)
    assert await apb_read(dut, 0x08) == 0x1F1F077F
    await apb_write(dut, 0x0C, 0xABCDEF65)
    assert await apb_read(dut, 0x0C) == 0x65
    await apb_write(dut, 0x14, 0xA57239C6)
    assert await apb_read(dut, 0x14) == 0xA57239C6
    await apb_write(dut, 0x30, 0xFFFFFFFF)
    assert await apb_read(dut, 0x30) == 0x3FF
    assert await apb_read(dut, 0x34) == 1  # AUDIT FIX: RXWM=15 > 8 makes RXREQ 0 (spec 315)
    assert int(dut.IRQ.value) == 1

    # Read-only and unmapped writes do not alter their targets.
    await apb_write(dut, 0x38, 0)
    await apb_write(dut, 0x20, 0xFFFFFFFF)
    await apb_write(dut, 0x28, 0xFFFFFFFF)
    await apb_write(dut, 0xFFC, 0xFFFFFFFF)
    assert await apb_read(dut, 0x38) == 0x49325331
    assert await apb_read(dut, 0x20) == 0
    assert await apb_read(dut, 0x28) == 0
    assert await apb_read(dut, 0xFFC) == 0

    # Format, frame length, and mute writes are blocked by EN.
    await apb_write(dut, 0x00, 1)
    await apb_write(dut, 0x08, 0)
    await apb_write(dut, 0x0C, 0)
    await apb_write(dut, 0x14, 0)
    assert await apb_read(dut, 0x08) == 0x1F1F077F
    assert await apb_read(dut, 0x0C) == 0x65
    assert await apb_read(dut, 0x14) == 0xA57239C6
    await apb_write(dut, 0x00, 0)

    # A stopped bit clock cannot acknowledge a slot-mask update.
    await apb_write(dut, 0x10, 0xA55A)
    assert await apb_read(dut, 0x10) == 0xA55A
    assert (await apb_read(dut, 0x1C)) & 0x1000
    await apb_write(dut, 0x10, 0x1234)
    assert await apb_read(dut, 0x10) == 0xA55A

    # Soft reset clears PEND but retains configuration and interrupt enables.
    await apb_write(dut, 0x04, 4)
    assert ((await apb_read(dut, 0x1C)) & 0x1FFF) == 0
    assert await apb_read(dut, 0x10) == 0xA55A
    assert await apb_read(dut, 0x08) == 0x1F1F077F
    assert await apb_read(dut, 0x0C) == 0x65
    assert await apb_read(dut, 0x14) == 0xA57239C6
    assert await apb_read(dut, 0x18) == 0x0F0F
    assert await apb_read(dut, 0x30) == 0x3FF

    # Live interrupt thresholds and FIFO capacity.
    await apb_write(dut, 0x18, 0x0403)
    for i in range(8):
        await apb_write(dut, 0x24, 0x10203040 + i)
        assert (await apb_read(dut, 0x20)) == i + 1
        ris = await apb_read(dut, 0x2C)
        assert (ris & 1) == (1 if i + 1 <= 3 else 0)
        assert (ris & 2) == 0
    await apb_write(dut, 0x24, 0xDEADBEEF)
    assert await apb_read(dut, 0x20) == 8
    assert (await apb_read(dut, 0x2C)) & 0x200
    assert (await apb_read(dut, 0x34)) & 0x200
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, 0x2C, 0x203)
    assert ((await apb_read(dut, 0x2C)) & 0x203) == 0
    await apb_write(dut, 0x18, 0x0008)
    assert ((await apb_read(dut, 0x2C)) & 3) == 3
    await apb_write(dut, 0x2C, 3)
    assert ((await apb_read(dut, 0x2C)) & 3) == 3
    await apb_write(dut, 0x30, 0)
    assert await apb_read(dut, 0x34) == 0
    assert int(dut.IRQ.value) == 0

    await apb_write(dut, 0x04, 1)
    assert await apb_read(dut, 0x20) == 0
    assert await apb_read(dut, 0x04) == 0
    await apb_write(dut, 0x24, 0xFEDCBA98)
    assert await apb_read(dut, 0x20) == 1
    await apb_write(dut, 0x04, 4)
    assert await apb_read(dut, 0x20) == 0
    assert ((await apb_read(dut, 0x2C)) & 0x3FC) == 0


@cocotb.test()
async def clock_loss_timing(dut):
    await start(dut)
    await apb_write(dut, 0x00, 0x0400)
    await ClockCycles(dut.PCLK, 12)

    # Continuously observe STATUS without performing read accesses.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1C
    dut.bclk_i.value = 1

    for k in range(1, 9):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        lost = (int(dut.PRDATA.value) >> 13) & 1
        expected = 1 if k < 3 or k == 8 else 0
        assert lost == expected, ("rising transition", k, lost)
        await FallingEdge(dut.PCLK)

    dut.bclk_i.value = 0
    for k in range(1, 4):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        lost = (int(dut.PRDATA.value) >> 13) & 1
        assert lost == (1 if k < 3 else 0), ("falling transition", k, lost)
        await FallingEdge(dut.PCLK)

    dut.PSEL.value = 0
    await apb_write(dut, 0x00, 0)
    assert (await apb_read(dut, 0x1C) & 0x2000) == 0
    assert (await apb_read(dut, 0x2C)) & 0x100
    await apb_write(dut, 0x2C, 0x100)
    assert ((await apb_read(dut, 0x2C)) & 0x100) == 0


async def tdm_case(dut, lsb_first, sign_extend, tx_mask, rx_mask, mask_zero):
    await apb_write(dut, 0x00, 0)
    # Two eight-bit slots, five data bits per slot, one-bit sync delay.
    fmt = 1 | 2 | (1 << 8) | (7 << 16) | (4 << 24)
    if lsb_first:
        fmt |= 1 << 4
    if sign_extend:
        fmt |= 1 << 5
    if mask_zero:
        fmt |= 1 << 6
    await apb_write(dut, 0x08, fmt)
    await apb_write(dut, 0x0C, 15)
    await apb_write(dut, 0x10, (rx_mask << 8) | tx_mask)

    words = [
        0x80000013, 0x1234560A, 0xFFFFFF1D, 0xA5A5A504,
        0x00000017, 0x87654301, 0x5555551E, 0xCAFEB00B,
    ]
    for word in words:
        await apb_write(dut, 0x24, word)

    # Release the bit-clock resets and acknowledge the slot-mask update.
    for i in range(8):
        await serial_bit(dut, 0, 0)
    assert ((await apb_read(dut, 0x1C)) & 0x1000) == 0
    await apb_write(dut, 0x00, 1)
    for i in range(8):
        await serial_bit(dut, 0, 0)
    assert ((await apb_read(dut, 0x1C)) & 3) == 1

    # First pulse enters LOCK; the pulse exactly one frame later enters RUN.
    await serial_bit(dut, 1, 0)
    assert ((await apb_read(dut, 0x1C)) & 3) == 2
    for i in range(15):
        await serial_bit(dut, 0, 0)
    driven = await serial_bit(dut, 1, 0)
    status = await apb_read(dut, 0x1C)
    assert (status & 7) == 7
    assert (await apb_read(dut, 0x2C)) & 0x80

    rx_values = [
        [0x13, 0x0A],
        [0x1D, 0x04],
        [0x17, 0x01],
    ]
    tx_index = 0
    expected_rx = []
    for frame in range(3):
        for slot in range(2):
            enabled_tx = (tx_mask >> slot) & 1
            enabled_rx = (rx_mask >> slot) & 1
            if enabled_tx:
                word = words[tx_index]
                tx_index += 1
            else:
                word = 0
            received = rx_values[frame][slot]
            if enabled_rx:
                expected = received
                if sign_extend and (received & 0x10):
                    expected |= 0xFFFFFFE0
                expected_rx.append(expected)

            for j in range(8):
                if enabled_tx:
                    oe = 1
                    if j < 5:
                        bit_index = j if lsb_first else 4 - j
                        out_bit = (word >> bit_index) & 1
                    else:
                        out_bit = 0
                else:
                    oe = mask_zero
                    out_bit = 0
                assert driven == (oe, out_bit), (
                    "serial output", frame, slot, j, driven, oe, out_bit
                )

                if j < 5:
                    bit_index = j if lsb_first else 4 - j
                    in_bit = (received >> bit_index) & 1
                else:
                    # Padding must not be included in the received word.
                    in_bit = (frame + slot + j) & 1
                fs = 1 if slot == 1 and j == 7 else 0
                driven = await serial_bit(dut, fs, in_bit)

    # The final frame-end also loaded slot zero of the next frame.
    extra_load = 1 if tx_mask & 1 else 0
    levels = await apb_read(dut, 0x20)
    assert (levels & 15) == 8 - tx_index - extra_load
    assert ((levels >> 8) & 15) == len(expected_rx)
    for index, expected in enumerate(expected_rx):
        assert await apb_read(dut, 0x28) == expected, ("rx", index, expected)
        levels = await apb_read(dut, 0x20)
        assert ((levels >> 8) & 15) == len(expected_rx) - index - 1
    assert await apb_read(dut, 0x28) == 0
    assert ((await apb_read(dut, 0x2C)) & 0x7C) == 0


@cocotb.test()
async def tdm_serial_and_fifo(dut):
    await start(dut)
    await tdm_case(dut, 0, 0, 3, 3, 0)
    await reset_again(dut)
    await tdm_case(dut, 1, 1, 2, 1, 1)
