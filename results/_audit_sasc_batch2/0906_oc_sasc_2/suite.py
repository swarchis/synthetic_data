import cocotb
from cocotb.triggers import Timer
from random import Random


async def tick(dut, count=1):
    for unused in range(count):
        dut.clk.value = 0
        await Timer(5, unit="ns")
        dut.clk.value = 1
        await Timer(5, unit="ns")


async def reset(dut, div0=3, div1=2, loop=0, cts=1):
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
    await tick(dut, 12)
    dut.rst.value = 1
    await tick(dut, 20)
    assert int(dut.txd_o.value) == 1
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1


async def push_tx(dut, value):
    dut.din_i.value = value
    dut.we_i.value = 1
    await tick(dut)
    dut.we_i.value = 0


async def pop_rx(dut):
    dut.re_i.value = 1
    await tick(dut)
    dut.re_i.value = 0


async def send_rx(dut, value, period, stop=1):
    bits = [0]
    for bit in range(8):
        bits.append((value >> bit) & 1)
    bits.append(stop)
    for bit in bits:
        dut.rxd_i.value = bit
        await tick(dut, period)
    dut.rxd_i.value = 1
    await tick(dut, 3 * period)


def check_frames(samples, values, period):
    pos = 0
    for value in values:
        while pos < len(samples) and samples[pos] == 1:
            pos += 1
        assert pos < len(samples), "missing transmitted frame"
        start = pos
        expected = [0]
        for bit in range(8):
            expected.append((value >> bit) & 1)
        expected.append(1)
        assert start + 10 * period <= len(samples), "truncated capture"
        for bit in range(10):
            for offset in range(period):
                actual = samples[start + bit * period + offset]
                assert actual == expected[bit], (
                    "TX waveform mismatch: byte "
                    + str(value)
                    + ", bit "
                    + str(bit)
                    + ", offset "
                    + str(offset)
                )
        pos = start + 10 * period
    assert all(bit == 1 for bit in samples[pos:]), "unexpected extra TX frame"


@cocotb.test()
async def fifo_pointer_and_reset_test(dut):
    await reset(dut)

    # CTS prevents transmitter reads. Exercise writes even when the FIFO is full.
    rng = Random(2107)
    write_pointer = 0
    wrapped = 0
    for cycle in range(100):
        write = 1 if cycle < 12 else rng.randrange(2)
        dut.we_i.value = write
        dut.din_i.value = rng.randrange(256)
        await tick(dut)
        if write:
            write_pointer = (write_pointer + 1) & 3
            if write_pointer == 0:
                wrapped = 1
        expected_full = int(write_pointer == 0 and wrapped == 1)
        assert int(dut.full_o.value) == expected_full
        assert int(dut.txd_o.value) == 1
    dut.we_i.value = 0

    # The pointers and wrapped flags reset asynchronously.
    dut.rst.value = 0
    await Timer(1, unit="ns")
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1
    await tick(dut, 10)
    dut.rst.value = 1
    await tick(dut, 20)

    # Reads from an empty RX FIFO still advance its read pointer.
    for read_number in range(1, 13):
        await pop_rx(dut)
        assert int(dut.empty_o.value) == int(read_number % 4 == 0)
        assert int(dut.rts_o.value) == 0

    # Reset restores both pointers even after underflow.
    dut.rst.value = 0
    await Timer(1, unit="ns")
    assert int(dut.empty_o.value) == 1
    await tick(dut, 10)
    dut.rst.value = 1
    await tick(dut, 10)
    assert int(dut.empty_o.value) == 1
    assert int(dut.full_o.value) == 0


@cocotb.test()
async def transmit_timing_and_loopback(dut):
    cases = [
        (3, 2, [0x00, 0xFF, 0xA5, 0x39]),
        (2, 3, [0x81, 0x7E, 0x55, 0xC3]),
        (4, 2, [0x01, 0x80, 0x12, 0xED]),
    ]
    for div0, div1, values in cases:
        period = 4 * (div0 + 2) * div1
        await reset(dut, div0, div1, loop=1, cts=1)
        for index, value in enumerate(values):
            await push_tx(dut, value)
            assert int(dut.full_o.value) == int(index == 3)

        # A full FIFO must remain queued while CTS is asserted.
        for unused in range(3 * period):
            await tick(dut)
            assert int(dut.txd_o.value) == 1
            assert int(dut.full_o.value) == 1
            assert int(dut.empty_o.value) == 1

        dut.cts_i.value = 0
        samples = []
        for unused in range(55 * period):
            await tick(dut)
            samples.append(int(dut.txd_o.value))
        check_frames(samples, values, period)
        assert int(dut.full_o.value) == 0

        # Loopback must have received the same four bytes in FIFO order.
        assert int(dut.empty_o.value) == 0
        assert int(dut.rts_o.value) == 1
        for index, value in enumerate(values):
            assert int(dut.dout_o.value) == value
            await pop_rx(dut)
            if index == 0:
                # RTS reports the previous cycle's full flag.
                assert int(dut.rts_o.value) == 1
                await tick(dut)
                assert int(dut.rts_o.value) == 0
        assert int(dut.empty_o.value) == 1


@cocotb.test()
async def external_receive_full_and_wrap(dut):
    div0, div1 = 3, 2
    period = 4 * (div0 + 2) * div1
    await reset(dut, div0, div1, loop=0, cts=1)

    first = [0x96, 0x00, 0xFF, 0x53]
    for index, value in enumerate(first):
        await send_rx(dut, value, period)
        assert int(dut.empty_o.value) == 0
        assert int(dut.rts_o.value) == int(index == 3)

    # A received byte is discarded when the RX FIFO is full.
    await send_rx(dut, 0xE7, period)
    assert int(dut.rts_o.value) == 1
    for index, value in enumerate(first):
        assert int(dut.dout_o.value) == value
        await pop_rx(dut)
        if index == 0:
            assert int(dut.rts_o.value) == 1
            await tick(dut)
            assert int(dut.rts_o.value) == 0
        assert int(dut.empty_o.value) == int(index == 3)

    # Refill after pointer wrap. The receiver does not check the stop bit.
    second = [0xA6, 0x41, 0xFE, 0x18]
    for index, value in enumerate(second):
        await send_rx(dut, value, period, stop=0 if index == 1 else 1)
    assert int(dut.rts_o.value) == 1
    for value in second:
        assert int(dut.empty_o.value) == 0
        assert int(dut.dout_o.value) == value
        await pop_rx(dut)
    assert int(dut.empty_o.value) == 1
    await tick(dut, 3)
    assert int(dut.rts_o.value) == 0


@cocotb.test()
async def cts_does_not_interrupt_a_frame(dut):
    div0, div1 = 3, 2
    period = 4 * (div0 + 2) * div1
    await reset(dut, div0, div1, loop=0, cts=1)
    await push_tx(dut, 0x35)
    await push_tx(dut, 0xCA)

    dut.cts_i.value = 0
    found = False
    for unused in range(10 * period):
        await tick(dut)
        if int(dut.txd_o.value) == 0:
            found = True
            break
    assert found, "first frame did not start"

    # Stop new frames after the first start; the current frame must finish.
    dut.cts_i.value = 1
    samples = [0]
    for unused in range(14 * period):
        await tick(dut)
        samples.append(int(dut.txd_o.value))
    check_frames(samples, [0x35], period)

    dut.cts_i.value = 0
    samples = []
    for unused in range(15 * period):
        await tick(dut)
        samples.append(int(dut.txd_o.value))
    check_frames(samples, [0xCA], period)
