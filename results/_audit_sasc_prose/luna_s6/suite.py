import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10


async def initialize(dut):
    """Start the clock, reset the design, and select internal loopback."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())

    dut.div0.value = 0
    dut.div1.value = 0
    dut.loop.value = 1
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0

    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")


async def enqueue(dut, value):
    await FallingEdge(dut.clk)
    dut.din_i.value = value
    dut.we_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    dut.we_i.value = 0


async def wait_for_receive_full(dut, limit=3000):
    for _ in range(limit):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if int(dut.rts_o.value):
            return
    assert False, "receive FIFO did not become full before the cycle limit"


async def wait_for_receive_data(dut, limit=3000):
    for _ in range(limit):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if not int(dut.empty_o.value):
            return
    assert False, "no received byte appeared before the cycle limit"


async def pop_receive_byte(dut):
    assert int(dut.empty_o.value) == 0, "attempted to read an empty receive FIFO"
    value = int(dut.dout_o.value)

    await FallingEdge(dut.clk)
    dut.re_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    dut.re_i.value = 0

    return value


@cocotb.test()
async def transmit_fifo_cts_and_loopback(dut):
    await initialize(dut)

    assert int(dut.txd_o.value) == 1
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0

    # CTS prevents frames from starting while allowing the TX FIFO to fill.
    dut.cts_i.value = 1
    sent = [0x00, 0xA5, 0x3C, 0xFF]
    for value in sent:
        await enqueue(dut, value)

    assert int(dut.full_o.value) == 1, "TX FIFO should be full after four writes"

    # Allow several baud ticks: the transmitter must remain idle while CTS is high.
    await ClockCycles(dut.clk, 100)
    await Timer(1, unit="ns")
    assert int(dut.txd_o.value) == 1
    assert int(dut.full_o.value) == 1

    dut.cts_i.value = 0
    await wait_for_receive_full(dut)

    received = []
    for _ in sent:
        await wait_for_receive_data(dut)
        received.append(await pop_receive_byte(dut))

    assert received == sent, "loopback bytes should preserve TX FIFO order"
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0


@cocotb.test()
async def receive_fifo_full_drops_new_byte(dut):
    await initialize(dut)

    original = [0x12, 0x80, 0x5A, 0xE7]
    for value in original:
        await enqueue(dut, value)

    await wait_for_receive_full(dut)
    assert int(dut.empty_o.value) == 0

    # The receive FIFO is full. A later complete frame must not replace its
    # existing contents.
    await enqueue(dut, 0x39)
    await ClockCycles(dut.clk, 500)
    await Timer(1, unit="ns")
    assert int(dut.rts_o.value) == 1
    assert int(dut.empty_o.value) == 0
    assert int(dut.dout_o.value) == original[0]

    received = []
    for _ in original:
        assert int(dut.empty_o.value) == 0
        received.append(await pop_receive_byte(dut))

    assert received == original, "full receive FIFO should retain its queued bytes"
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0
