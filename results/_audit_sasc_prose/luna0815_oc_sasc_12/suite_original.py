import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer


CLK_NS = 10


async def start(dut):
    """Start the clock, drive idle inputs, hold reset for eight cycles, then release it."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.div0.value = 0
    dut.div1.value = 0
    dut.loop.value = 0
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst.value = 1


async def settle_cycles(dut, count):
    await ClockCycles(dut.clk, count)
    await Timer(1, unit="ns")


async def push_byte(dut, value):
    await FallingEdge(dut.clk)
    dut.din_i.value = value
    dut.we_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    dut.we_i.value = 0


async def capture_txd(dut, count):
    samples = []
    for _ in range(count):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        samples.append(int(dut.txd_o.value))
    return samples


@cocotb.test()
async def transmit_frame_and_respect_cts(dut):
    await start(dut)

    # With these settings, successive bit ticks are 16 system clocks apart.
    dut.div0.value = 1
    dut.div1.value = 1
    dut.loop.value = 0
    dut.rxd_i.value = 1
    dut.cts_i.value = 1
    await settle_cycles(dut, 80)

    await push_byte(dut, 0xA6)

    # A queued byte must not start a frame while CTS is inactive.
    blocked = await capture_txd(dut, 100)
    assert all(value == 1 for value in blocked), "TX started while cts_i was high"

    dut.cts_i.value = 0
    trace = await capture_txd(dut, 300)

    # Find the start-bit transition, then check the center of each UART bit.
    start_index = None
    for index in range(1, len(trace)):
        if trace[index - 1] == 1 and trace[index] == 0:
            start_index = index
            break
    assert start_index is not None, "No transmitted start bit was observed"

    bit_period = 16
    expected_bits = [0]
    expected_bits.extend((0xA6 >> bit) & 1 for bit in range(8))
    expected_bits.append(1)

    for bit_index, expected in enumerate(expected_bits):
        sample_index = start_index + bit_index * bit_period + bit_period // 2
        assert sample_index < len(trace), "Trace ended before the transmitted frame"
        assert trace[sample_index] == expected, (
            f"TX bit {bit_index}: expected {expected}, got {trace[sample_index]}"
        )

    idle_sample = start_index + 10 * bit_period + bit_period // 2
    assert idle_sample < len(trace), "Trace ended before post-frame idle could be checked"
    assert trace[idle_sample] == 1, "TX did not return to the idle-high level"


@cocotb.test()
async def loopback_receive_fifo_and_rts(dut):
    await start(dut)

    dut.div0.value = 1
    dut.div1.value = 1
    dut.loop.value = 1
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    await settle_cycles(dut, 80)

    received = [0x00, 0xA5, 0x3C, 0xFF]
    for value in received:
        await push_byte(dut, value)

    assert int(dut.full_o.value) == 1, "TX FIFO did not report full after four writes"

    # Allow all four frames to transmit and pass through the receiver.
    await settle_cycles(dut, 1800)

    assert int(dut.empty_o.value) == 0, "Loopback receiver did not produce any bytes"
    assert int(dut.rts_o.value) == 1, "RTS did not assert when the receive FIFO became full"
    assert int(dut.dout_o.value) == received[0], "Wrong first byte in the receive FIFO"

    for index in range(len(received)):
        assert int(dut.empty_o.value) == 0, f"Receive FIFO became empty before byte {index}"
        assert int(dut.dout_o.value) == received[index], (
            f"Receive FIFO byte {index}: expected {received[index]:02x}, "
            f"got {int(dut.dout_o.value):02x}"
        )

        await FallingEdge(dut.clk)
        dut.re_i.value = 1
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        dut.re_i.value = 0

        if index + 1 < len(received):
            assert int(dut.empty_o.value) == 0, "Receive FIFO emptied too early"
            assert int(dut.dout_o.value) == received[index + 1], (
                f"Wrong byte after popping byte {index}"
            )

    assert int(dut.empty_o.value) == 1, "Receive FIFO did not become empty after four reads"
    await settle_cycles(dut, 3)
    assert int(dut.rts_o.value) == 0, "RTS did not deassert after the receive FIFO was drained"
