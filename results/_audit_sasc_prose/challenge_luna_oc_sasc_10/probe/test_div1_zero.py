"""Probe on the golden RTL: is div1 = 0 dead only when held since reset, or also when entered while running?

A: div0 = 0, div1 = 0 from power-up (the suite's start()), 8 reset edges, one byte queued in loopback.
B: div0 = 0, div1 = 1 from reset; after 100 + k cycles (k = 0..11, every phase of the 3-cycle stage-2
   loop and the 4-rise bit loop) div1 is set to 0; then one byte is queued in loopback.
C: as B but div0 = 1 (stage 1 done no longer high every cycle).
Counts over 3000 cycles after the switch (A: after reset): oversampling ticks (brg.sio_ce_x4), bit ticks
(brg.sio_ce), txd_o changes, and the received byte (top-level dout_o / empty_o).
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge


async def start(dut, div0, div1, clock=True):
    if clock:
        cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    dut.div0.value = div0
    dut.div1.value = div1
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


async def queue_and_count(dut, n=3000, byte=0xA5):
    await FallingEdge(dut.clk)
    dut.din_i.value = byte
    dut.we_i.value = 1
    await FallingEdge(dut.clk)
    dut.we_i.value = 0
    x4 = ce = txd_changes = 0
    last = int(dut.txd_o.value)
    first_rx = None
    for c in range(n):
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        x4 += int(dut.brg.sio_ce_x4.value) if dut.brg.sio_ce_x4.value.is_resolvable else 0
        ce += int(dut.brg.sio_ce.value) if dut.brg.sio_ce.value.is_resolvable else 0
        t = int(dut.txd_o.value)
        txd_changes += t != last
        last = t
        if first_rx is None and int(dut.empty_o.value) == 0:
            first_rx = c
    rx = None if first_rx is None else hex(int(dut.dout_o.value))
    return dict(x4=x4, bit_ticks=ce, txd_changes=txd_changes, rx_byte=rx, rx_after_cycles=first_rx)


@cocotb.test()
async def a_div1_zero_since_reset(dut):
    await start(dut, 0, 0)
    r = await queue_and_count(dut)
    dut._log.info(f"PROBE A div0=0 div1=0 held since reset: {r}")


async def switch_run(dut, div0, k):
    await start(dut, div0, 1, clock=(k == 0))
    for _ in range(100 + k):
        await FallingEdge(dut.clk)
    dut.div1.value = 0
    r = await queue_and_count(dut)
    return r


@cocotb.test()
async def b_div1_zero_entered_while_running_div0_0(dut):
    for k in range(12):
        r = await switch_run(dut, 0, k)
        dut._log.info(f"PROBE B div0=0, div1 1->0 while running, phase k={k:2d}: {r}")


@cocotb.test()
async def c_div1_zero_entered_while_running_div0_1(dut):
    for k in range(4):
        r = await switch_run(dut, 1, k)
        dut._log.info(f"PROBE C div0=1, div1 1->0 while running, phase k={k}: {r}")
