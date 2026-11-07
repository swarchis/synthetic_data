import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10


async def settle(dut, cycles):
    await ClockCycles(dut.clk, cycles)
    await Timer(1, "ns")


async def push_tx(dut, value):
    await FallingEdge(dut.clk)
    dut.din_i.value = value
    dut.we_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    dut.we_i.value = 0


async def pop_rx(dut):
    await FallingEdge(dut.clk)
    dut.re_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    dut.re_i.value = 0


@cocotb.test()
async def serial_fifo_loopback(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())

    dut.div0.value = 0
    dut.div1.value = 0
    dut.loop.value = 0
    dut.rxd_i.value = 1
    dut.cts_i.value = 1
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0

    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await settle(dut, 20)

    # With loopback disabled and the external line idle, a transmitted frame
    # must not appear in the receive FIFO.
    dut.cts_i.value = 0
    await push_tx(dut, 0xA5)
    await settle(dut, 1200)
    assert int(dut.empty_o.value) == 1

    # Block transmission and fill the four-entry transmit FIFO.
    dut.cts_i.value = 1
    await settle(dut, 20)
    for value in (0x00, 0x96, 0x3C, 0xE1):
        await push_tx(dut, value)
    await settle(dut, 4)
    assert int(dut.full_o.value) == 1

    # Enable internal loopback and let the queued frames reach the receiver.
    dut.loop.value = 1
    dut.cts_i.value = 0
    await settle(dut, 6000)

    assert int(dut.empty_o.value) == 0
    assert int(dut.full_o.value) == 0
    assert int(dut.rts_o.value) == 1

    for expected in (0x00, 0x96, 0x3C, 0xE1):
        assert int(dut.empty_o.value) == 0
        assert int(dut.dout_o.value) == expected
        await pop_rx(dut)

    await settle(dut, 3)
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0

    # Reset clears FIFO status and restores the serial output to idle.
    dut.rst.value = 0
    await ClockCycles(dut.clk, 8)
    await Timer(1, "ns")
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1
    assert int(dut.txd_o.value) == 1

    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await settle(dut, 4)
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1
