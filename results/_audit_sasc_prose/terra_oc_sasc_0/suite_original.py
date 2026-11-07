import cocotb
from cocotb.triggers import Timer
from random import Random


async def cycle(dut):
    await Timer(5, unit="ns")
    dut.clk.value = 1
    await Timer(5, unit="ns")
    dut.clk.value = 0


async def cycles(dut, count):
    for _ in range(count):
        await cycle(dut)


async def reset(dut, div0=3, div1=4, loop=0, cts=1):
    dut.clk.value = 0
    dut.rst.value = 0
    dut.div0.value = div0
    dut.div1.value = div1
    dut.loop.value = loop
    dut.rxd_i.value = 1
    dut.cts_i.value = cts
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    await cycles(dut, 12)
    dut.rst.value = 1
    await cycles(dut, 100)
    assert int(dut.empty_o.value) == 1
    assert int(dut.full_o.value) == 0
    assert int(dut.rts_o.value) == 0
    assert int(dut.txd_o.value) == 1


async def push_tx(dut, value):
    dut.din_i.value = value
    dut.we_i.value = 1
    await cycle(dut)
    dut.we_i.value = 0


async def send_rx(dut, value, bit_cycles, stop=1, gap=160):
    dut.rxd_i.value = 0
    await cycles(dut, bit_cycles)
    for bit in range(8):
        dut.rxd_i.value = (value >> bit) & 1
        await cycles(dut, bit_cycles)
    dut.rxd_i.value = stop
    await cycles(dut, bit_cycles)
    dut.rxd_i.value = 1
    await cycles(dut, gap)


async def pop_rx(dut):
    dut.re_i.value = 1
    await cycle(dut)
    dut.re_i.value = 0


async def find_tx_start(dut, limit):
    for _ in range(limit):
        await cycle(dut)
        if int(dut.txd_o.value) == 0:
            return
    assert False, "Timed out waiting for a transmitted start bit"


async def check_tx_frame(dut, value, bit_cycles):
    # The first cycle of the start bit has already been observed.
    bits = [0]
    for bit in range(8):
        bits.append((value >> bit) & 1)
    bits.append(1)

    assert int(dut.txd_o.value) == 0
    for index in range(10):
        first = 1 if index == 0 else 0
        for _ in range(first, bit_cycles):
            await cycle(dut)
            actual = int(dut.txd_o.value)
            assert actual == bits[index], (
                "TX byte %02x bit %d: got %d, expected %d"
                % (value, index, actual, bits[index])
            )


@cocotb.test()
async def transmit_fifo_flags_and_reset(dut):
    await reset(dut)

    # With CTS asserted, there are no transmitter reads. Model the specified
    # pointer and wrapped-flag behavior, including writes while full.
    write_pointer = 0
    wrapped = 0
    rng = Random(91827)
    for index in range(500):
        write = 1 if index < 12 else rng.randrange(4) != 0
        dut.we_i.value = int(write)
        dut.din_i.value = rng.randrange(256)
        await cycle(dut)
        if write:
            write_pointer = (write_pointer + 1) & 3
            if write_pointer == 0:
                wrapped = 1
        expected_full = int(write_pointer == 0 and wrapped == 1)
        assert int(dut.full_o.value) == expected_full
        assert int(dut.txd_o.value) == 1
        assert int(dut.empty_o.value) == 1

    dut.we_i.value = 0
    # Put the FIFO in the full state before testing asynchronous pointer reset.
    while int(dut.full_o.value) == 0:
        await push_tx(dut, 0xA5)

    dut.rst.value = 0
    await Timer(1, unit="ns")
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1
    await cycles(dut, 12)
    dut.rst.value = 1
    await cycles(dut, 100)
    assert int(dut.full_o.value) == 0
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def transmit_and_loopback(dut):
    # For these divisors the oversampling period is (div0 + 2) * div1.
    settings = [
        (3, 4, [0x00, 0xFF, 0x96, 0x35]),
        (1, 3, [0xA5, 0x01, 0x80, 0x7E]),
        (5, 3, [0x55, 0xAA, 0xF0, 0x0F]),
    ]

    for div0, div1, values in settings:
        bit_cycles = 4 * (div0 + 2) * div1
        await reset(dut, div0, div1, loop=1, cts=1)

        # The external input must not affect the receiver in loopback mode.
        dut.rxd_i.value = 0
        for index in range(4):
            await push_tx(dut, values[index])
            assert int(dut.full_o.value) == int(index == 3)

        await cycles(dut, bit_cycles * 5)
        assert int(dut.txd_o.value) == 1
        assert int(dut.full_o.value) == 1
        assert int(dut.empty_o.value) == 1

        dut.cts_i.value = 0
        await find_tx_start(dut, bit_cycles * 8)
        assert int(dut.full_o.value) == 0

        # CTS may stop the next frame, but must not interrupt this one.
        dut.cts_i.value = 1
        await check_tx_frame(dut, values[0], bit_cycles)
        await cycles(dut, bit_cycles * 4)
        assert int(dut.txd_o.value) == 1

        dut.cts_i.value = 0
        for value in values[1:]:
            await find_tx_start(dut, bit_cycles * 8)
            await check_tx_frame(dut, value, bit_cycles)

        await cycles(dut, bit_cycles * 4)
        assert int(dut.txd_o.value) == 1
        assert int(dut.empty_o.value) == 0
        assert int(dut.rts_o.value) == 1

        for index in range(4):
            assert int(dut.dout_o.value) == values[index]
            assert int(dut.empty_o.value) == 0
            await pop_rx(dut)
            if index == 0:
                # RTS reports the previous cycle's full flag.
                assert int(dut.rts_o.value) == 1
                await cycle(dut)
                assert int(dut.rts_o.value) == 0
        assert int(dut.empty_o.value) == 1


@cocotb.test()
async def receive_fifo_overflow_and_underflow(dut):
    await reset(dut)
    bit_cycles = 80
    values = [0x00, 0xFF, 0xA6, 0x59]

    for index, value in enumerate(values):
        await send_rx(dut, value, bit_cycles)
        assert int(dut.empty_o.value) == 0
        assert int(dut.dout_o.value) == values[0]
        assert int(dut.rts_o.value) == int(index == 3)

    # A received byte is discarded while the FIFO is full.
    await send_rx(dut, 0x3C, bit_cycles)
    assert int(dut.rts_o.value) == 1

    for index, value in enumerate(values):
        assert int(dut.empty_o.value) == 0
        assert int(dut.dout_o.value) == value
        await pop_rx(dut)
        if index == 0:
            assert int(dut.rts_o.value) == 1
            await cycle(dut)
            assert int(dut.rts_o.value) == 0
    assert int(dut.empty_o.value) == 1

    # Reads from empty still advance the read pointer. All four entries are
    # known, so the exposed old data can be checked as well as empty_o.
    await pop_rx(dut)
    assert int(dut.empty_o.value) == 0
    assert int(dut.dout_o.value) == values[1]
    await pop_rx(dut)
    assert int(dut.dout_o.value) == values[2]
    await pop_rx(dut)
    assert int(dut.dout_o.value) == values[3]
    await pop_rx(dut)
    assert int(dut.empty_o.value) == 1

    # A low stop bit is not rejected.
    await send_rx(dut, 0x69, bit_cycles, stop=0)
    assert int(dut.empty_o.value) == 0
    assert int(dut.dout_o.value) == 0x69
    await pop_rx(dut)
    assert int(dut.empty_o.value) == 1


@cocotb.test()
async def receive_patterns_and_baud_settings(dut):
    cases = [
        (3, 4, [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80]),
        (1, 3, [0x55, 0xAA, 0x81, 0x7E, 0xC3, 0x3C]),
        (5, 3, [0x00, 0xFF, 0x12, 0xED, 0x96, 0x69]),
    ]

    for div0, div1, values in cases:
        await reset(dut, div0, div1)
        bit_cycles = 4 * (div0 + 2) * div1
        for value in values:
            await send_rx(dut, value, bit_cycles, gap=bit_cycles * 2)
            assert int(dut.empty_o.value) == 0
            assert int(dut.dout_o.value) == value
            assert int(dut.rts_o.value) == 0
            await pop_rx(dut)
            assert int(dut.empty_o.value) == 1
