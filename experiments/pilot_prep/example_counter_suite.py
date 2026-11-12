import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10


async def start(dut):
    """Start the clock and hold reset for two rising edges, then release it after a falling edge."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def count_after_edge(dut):
    """Wait for the next rising edge and return count as it settles after it."""
    await RisingEdge(dut.clk)
    await ReadOnly()
    return int(dut.count.value)


@cocotb.test()
async def reset_gives_zero(dut):
    await start(dut)
    await ReadOnly()
    assert int(dut.count.value) == 0, f"count after reset: {int(dut.count.value)}"


@cocotb.test()
async def counts_up_and_wraps(dut):
    await start(dut)
    expected = 0
    for _ in range(40):                     # more than two full wraps of the 4-bit count
        expected = (expected + 1) % 16
        got = await count_after_edge(dut)
        assert got == expected, f"expected {expected}, got {got}"


@cocotb.test()
async def reset_in_the_middle(dut):
    await start(dut)
    for _ in range(9):
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    for _ in range(3):                      # count stays 0 while reset is held
        got = await count_after_edge(dut)
        assert got == 0, f"count during reset: {got}"
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    for expected in (1, 2, 3):
        got = await count_after_edge(dut)
        assert got == expected, f"after reset release: expected {expected}, got {got}"
