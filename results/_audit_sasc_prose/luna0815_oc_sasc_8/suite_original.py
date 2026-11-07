import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10


async def start(dut):
    """Start the clock, drive idle inputs, hold reset for 8 cycles, then release it."""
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
    dut.loop.value = 1
    dut.rst.value = 1


async def wait_cycles(dut, cycles):
    await ClockCycles(dut.clk, cycles)
    await Timer(1, unit="ns")


async def push_tx(dut, value):
    await FallingEdge(dut.clk)
    dut.din_i.value = value
    dut.we_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    await FallingEdge(dut.clk)
    dut.we_i.value = 0


async def pop_rx(dut):
    await FallingEdge(dut.clk)
    dut.re_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    await FallingEdge(dut.clk)
    dut.re_i.value = 0


@cocotb.test()
async def reset_and_loopback_byte(dut):
    await start(dut)

    await wait_cycles(dut, 2)
    assert int(dut.txd_o.value) == 1
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0

    await push_tx(dut, 0xA6)
    await wait_cycles(dut, 600)

    assert int(dut.empty_o.value) == 0, "looped-back byte was not received"
    assert int(dut.dout_o.value) == 0xA6
    assert int(dut.txd_o.value) == 1, "transmitter did not return to idle"

    await pop_rx(dut)
    await wait_cycles(dut, 2)
    assert int(dut.empty_o.value) == 1


@cocotb.test()
async def tx_full_cts_and_four_byte_loopback(dut):
    await start(dut)

    # CTS prevents frames from starting while the transmit FIFO is filled.
    await FallingEdge(dut.clk)
    dut.cts_i.value = 1

    values = [0x00, 0xA5, 0x3C, 0xFF]
    for index, value in enumerate(values):
        await push_tx(dut, value)
        assert int(dut.full_o.value) == (1 if index == 3 else 0)

    await wait_cycles(dut, 80)
    assert int(dut.txd_o.value) == 1, "transmission started while CTS was asserted"
    assert int(dut.full_o.value) == 1

    await FallingEdge(dut.clk)
    dut.cts_i.value = 0

    # Allow all four frames to transmit and be received into the four-entry RX FIFO.
    await wait_cycles(dut, 1800)
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 0
    assert int(dut.rts_o.value) == 1, "RTS did not report a full receive FIFO"

    for value in values:
        assert int(dut.empty_o.value) == 0
        assert int(dut.dout_o.value) == value
        await pop_rx(dut)

    await wait_cycles(dut, 2)
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0
    assert int(dut.txd_o.value) == 1
