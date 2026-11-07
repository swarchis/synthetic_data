import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CLK_NS = 10
BIT_CYCLES = 24


async def start(dut, div0=2, div1=1, loopback=0):
    """Start the clock, initialize inputs, and hold reset low for eight cycles."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.div0.value = div0
    dut.div1.value = div1
    dut.loop.value = loopback
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0

    for _ in range(8):
        await RisingEdge(dut.clk)
        await Timer(1, "ns")

    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, "ns")


async def cycles(dut, count):
    for _ in range(count):
        await RisingEdge(dut.clk)
        await Timer(1, "ns")


async def write_tx_byte(dut, value):
    await FallingEdge(dut.clk)
    dut.din_i.value = value
    dut.we_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    dut.we_i.value = 0


@cocotb.test()
async def transmit_fifo_and_cts(dut):
    await start(dut)

    assert int(dut.empty_o.value) == 1
    assert int(dut.full_o.value) == 0
    assert int(dut.txd_o.value) == 1

    # Hold transmission off while filling the four-entry FIFO.
    dut.cts_i.value = 1
    expected = [0x35, 0xA6, 0x00, 0xF1]
    for value in expected:
        await write_tx_byte(dut, value)

    await cycles(dut, 3)
    assert int(dut.full_o.value) == 1
    assert int(dut.txd_o.value) == 1

    # CTS must prevent a queued frame from starting.
    await cycles(dut, 120)
    assert int(dut.txd_o.value) == 1
    assert int(dut.full_o.value) == 1

    dut.cts_i.value = 0
    samples = []
    for _ in range(1400):
        await RisingEdge(dut.clk)
        await Timer(1, "ns")
        samples.append(int(dut.txd_o.value))

    # The first falling edge is the start bit. The transmitter emits each
    # following frame after the preceding frame's stop-bit interval.
    first_fall = None
    previous = 1
    for index, value in enumerate(samples):
        if previous == 1 and value == 0:
            first_fall = index
            break
        previous = value

    assert first_fall is not None, "queued data did not produce a start bit"

    frame_spacing = 11 * BIT_CYCLES
    for frame_index, byte in enumerate(expected):
        start_index = first_fall + frame_index * frame_spacing

        # Check the start bit, all eight LSB-first data bits, and the stop bit
        # near the center of each bit interval.
        assert samples[start_index + BIT_CYCLES // 2] == 0
        for bit_index in range(8):
            sample_index = start_index + (bit_index + 1) * BIT_CYCLES + BIT_CYCLES // 2
            assert samples[sample_index] == ((byte >> bit_index) & 1), (
                f"frame {frame_index}, data bit {bit_index} was incorrect"
            )
        stop_index = start_index + 9 * BIT_CYCLES + BIT_CYCLES // 2
        assert samples[stop_index] == 1, f"frame {frame_index} had no stop bit"

    await cycles(dut, 5)
    assert int(dut.full_o.value) == 0


async def drive_rx_bit(dut, value, duration=BIT_CYCLES):
    await FallingEdge(dut.clk)
    dut.rxd_i.value = value
    await cycles(dut, duration)


@cocotb.test()
async def receive_uart_bytes(dut):
    await start(dut)

    # Let the input synchronizer and receiver settle at idle before the frame.
    await cycles(dut, 100)
    assert int(dut.empty_o.value) == 1

    byte = 0xA5
    await drive_rx_bit(dut, 0)  # start
    for bit_index in range(8):
        await drive_rx_bit(dut, (byte >> bit_index) & 1)
    await drive_rx_bit(dut, 1)  # stop and return to idle
    await drive_rx_bit(dut, 1, 100)

    assert int(dut.empty_o.value) == 0, "receiver did not enqueue the byte"
    assert int(dut.dout_o.value) == byte

    await FallingEdge(dut.clk)
    dut.re_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    dut.re_i.value = 0

    assert int(dut.empty_o.value) == 1
