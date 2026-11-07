import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, Timer

CLK_NS = 10


async def cycle(dut):
    """Wait for a rising edge and let nonblocking assignments settle."""
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")


async def start(dut, div0=1, div1=0, loop=0):
    """Start the clock, initialize inputs, reset, then release reset."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())

    dut.div0.value = div0
    dut.div1.value = div1
    dut.loop.value = loop
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0

    for _ in range(8):
        await cycle(dut)

    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await cycle(dut)


async def push_byte(dut, value):
    dut.din_i.value = value
    dut.we_i.value = 1
    await cycle(dut)
    dut.we_i.value = 0
    await cycle(dut)


@cocotb.test()
async def reset_and_transmit_frame(dut):
    """Check reset status, CTS gating, and the serial waveform for one byte."""
    await start(dut, div0=1, div1=0)

    assert int(dut.txd_o.value) == 1
    assert int(dut.empty_o.value) == 1
    assert int(dut.full_o.value) == 0

    # A queued byte must not start a frame while CTS is deasserted.
    dut.cts_i.value = 1
    await push_byte(dut, 0xA6)
    for _ in range(100):
        await cycle(dut)
        assert int(dut.txd_o.value) == 1

    dut.cts_i.value = 0

    # Wait, with a finite bound, for the falling edge of the start bit.
    found_start = False
    for _ in range(100):
        await cycle(dut)
        if int(dut.txd_o.value) == 0:
            found_start = True
            break
    assert found_start, "transmitter did not start a frame after CTS was asserted"

    # With div0=1 and div1=0, bit ticks are 16 clocks apart. Sample
    # halfway through each bit, starting halfway through the start bit.
    await _cycles(dut, 8)
    expected = [0] + [(0xA6 >> bit) & 1 for bit in range(8)] + [1]
    for index, bit in enumerate(expected):
        assert int(dut.txd_o.value) == bit, (
            f"wrong serial bit {index}: expected {bit}, "
            f"got {int(dut.txd_o.value)}"
        )
        if index != len(expected) - 1:
            await _cycles(dut, 16)

    await _cycles(dut, 16)
    assert int(dut.txd_o.value) == 1


async def _cycles(dut, count):
    for _ in range(count):
        await cycle(dut)


@cocotb.test()
async def transmit_fifo_full_and_cts(dut):
    """Check four-entry transmit FIFO capacity and that CTS holds queued data."""
    await start(dut, div0=1, div1=0)

    dut.cts_i.value = 1
    for value in (0x11, 0x22, 0x33, 0x44):
        await push_byte(dut, value)

    assert int(dut.full_o.value) == 1, "TX FIFO should be full after four writes"
    assert int(dut.txd_o.value) == 1

    # CTS prevents the transmitter from consuming any queued entries.
    for _ in range(80):
        await cycle(dut)
        assert int(dut.full_o.value) == 1
        assert int(dut.txd_o.value) == 1

    # Once CTS is asserted, the transmitter should eventually pop an entry.
    dut.cts_i.value = 0
    became_not_full = False
    for _ in range(120):
        await cycle(dut)
        if int(dut.full_o.value) == 0:
            became_not_full = True
            break
    assert became_not_full, "transmitter did not consume an entry after CTS was asserted"


@cocotb.test()
async def loopback_receive_fifo(dut):
    """Send several bytes through the internal serial loopback and read them back."""
    await start(dut, div0=3, div1=1, loop=1)

    values = [0x00, 0xA5, 0xD3]
    for value in values:
        await push_byte(dut, value)

    assert int(dut.empty_o.value) == 1 or int(dut.dout_o.value) == values[0]

    # Each frame takes only a few hundred clocks with these divider settings.
    # Read in order as soon as each byte becomes available.
    for index, expected in enumerate(values):
        available = False
        for _ in range(1200):
            if int(dut.empty_o.value) == 0:
                available = True
                break
            await cycle(dut)

        assert available, f"loopback receive timed out waiting for byte {index}"
        actual = int(dut.dout_o.value)
        assert actual == expected, (
            f"loopback byte {index}: expected 0x{expected:02x}, "
            f"got 0x{actual:02x}"
        )

        dut.re_i.value = 1
        await cycle(dut)
        dut.re_i.value = 0
        await cycle(dut)

    assert int(dut.empty_o.value) == 1, "receive FIFO should be empty after all reads"
