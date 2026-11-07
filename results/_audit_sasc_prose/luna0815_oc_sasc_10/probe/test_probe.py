"""Probe (auditor-written, not model code): what the golden sasc_sys baud generator does after the
model's reset sequence, with the model's divider setting (div0=0, div1=0) and with div1 changed to 1.

Counts, over 3000 cycles after reset release, with one byte written to the transmit FIFO, loop=1, cts_i=0:
  br_clr_high  cycles with the stage 2 done flag high (brg.br_clr)
  x4           oversampling ticks (brg.sio_ce_x4)
  ce           bit ticks (brg.sio_ce)
  txd_changes  changes of txd_o
  rx_writes    bytes that reached the receive FIFO (empty_o falling)
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge


async def run(dut, div0, div1, n=3000):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    # the model's start(): inputs set, rst low for 8 rising edges, released at a falling edge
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
    await FallingEdge(dut.clk)
    dut.din_i.value = 0xA5
    dut.we_i.value = 1
    await FallingEdge(dut.clk)
    dut.we_i.value = 0
    b = dut.brg
    c = dict(br_clr_high=0, x4=0, ce=0, txd_changes=0, rx_writes=0)
    last_txd, last_empty = int(dut.txd_o.value), int(dut.empty_o.value)
    first_ce = None
    for k in range(n):
        await FallingEdge(dut.clk)
        c["br_clr_high"] += int(b.br_clr.value)
        c["x4"] += int(b.sio_ce_x4.value)
        ce = int(b.sio_ce.value)
        c["ce"] += ce
        if ce and first_ce is None:
            first_ce = k
        t, e = int(dut.txd_o.value), int(dut.empty_o.value)
        c["txd_changes"] += t != last_txd
        c["rx_writes"] += last_empty == 1 and e == 0
        last_txd, last_empty = t, e
    dout = dut.dout_o.value
    dut._log.info(f"PROBE div0={div0} div1={div1} over {n} cycles: {c} first_bit_tick_at={first_ce} "
                  f"empty_o={int(dut.empty_o.value)} dout_o={dout} full_o={int(dut.full_o.value)} "
                  f"br_cnt={int(b.br_cnt.value)} cnt={int(b.cnt.value)}")


@cocotb.test()
async def probe_div0_0_div1_0(dut):
    await run(dut, 0, 0)


@cocotb.test()
async def probe_div0_0_div1_1(dut):
    await run(dut, 0, 1)
