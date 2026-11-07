import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer, with_timeout

CLK_NS = 10
BIT_CYCLES = 48


async def start(dut):
    """Start the clock, initialize inputs, reset, and allow the RX line to settle."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.div0.value = 2
    dut.div1.value = 2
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
    await ClockCycles(dut.clk, 100)


async def push_tx(dut, value):
    await FallingEdge(dut.clk)
    dut.din_i.value = value
    dut.we_i.value = 1
    await FallingEdge(dut.clk)
    dut.we_i.value = 0


async def pop_rx(dut):
    await FallingEdge(dut.clk)
    dut.re_i.value = 1
    await FallingEdge(dut.clk)
    dut.re_i.value = 0
    await Timer(1, "ns")


async def wait_for_rx_full(dut, limit=5000):
    for _ in range(limit):
        await ClockCycles(dut.clk, 1)
        await Timer(1, "ns")
        if int(dut.rts_o.value):
            return
    assert False, "Receive FIFO did not become full before the cycle limit"


async def receive_tx_frame(dut):
    """Wait for a transmitted start bit and sample all ten UART bit cells."""
    await with_timeout(FallingEdge(dut.txd_o), 200000, "ns")
    await Timer((BIT_CYCLES * CLK_NS) // 2, "ns")

    bits = []
    for index in range(10):
        bits.append(int(dut.txd_o.value))
        if index != 9:
            await Timer(BIT_CYCLES * CLK_NS, "ns")
    return bits


@cocotb.test()
async def tx_fifo_cts_and_serial_frames(dut):
    await start(dut)

    # CTS blocks transmission, but writes into the four-entry TX FIFO still work.
    dut.cts_i.value = 1
    values = [0x00, 0xA5, 0x3C, 0xFF]
    for value in values:
        await push_tx(dut, value)

    await Timer(1, "ns")
    assert int(dut.full_o.value) == 1, "TX FIFO should be full after four writes"
    assert int(dut.txd_o.value) == 1, "TX output should remain idle while CTS is asserted"

    # No frame may start while CTS is asserted.
    await ClockCycles(dut.clk, 200)
    await Timer(1, "ns")
    assert int(dut.txd_o.value) == 1, "CTS assertion must prevent a frame from starting"

    dut.cts_i.value = 0
    for value in values:
        bits = await receive_tx_frame(dut)
        expected = [0] + [(value >> bit) & 1 for bit in range(8)] + [1]
        assert bits == expected, (
            f"Incorrect UART frame for 0x{value:02X}: "
            f"expected {expected}, observed {bits}"
        )

    await Timer(1, "ns")
    assert int(dut.full_o.value) == 0, "TX FIFO should no longer be full after transmission"


@cocotb.test()
async def loopback_receive_fifo(dut):
    await start(dut)

    # Hold the transmitter until all four bytes are queued, then exercise
    # the serial receiver and the receive FIFO through the internal loopback.
    dut.loop.value = 1
    dut.cts_i.value = 1
    values = [0x96, 0x00, 0xE1, 0x5A]
    for value in values:
        await push_tx(dut, value)

    await Timer(1, "ns")
    assert int(dut.full_o.value) == 1, "TX FIFO should report full"

    dut.cts_i.value = 0
    await wait_for_rx_full(dut)

    assert int(dut.empty_o.value) == 0, "Receive FIFO must not be empty when full"
    for expected in values:
        await Timer(1, "ns")
        observed = int(dut.dout_o.value)
        assert observed == expected, (
            f"Loopback receive order/data mismatch: "
            f"expected 0x{expected:02X}, observed 0x{observed:02X}"
        )
        await pop_rx(dut)

    await Timer(1, "ns")
    assert int(dut.empty_o.value) == 1, "Receive FIFO should be empty after four reads"
