"""Auditor probe (not model code): on the golden RTL, with the suite's reset/enqueue sequence and
loop=1, count baud-generator ticks (internal brg.sio_ce_x4 / brg.sio_ce), txd_o toggles and rts_o
over 3000 cycles after the four writes, for div0/div1 = 0/0, 5/0, 0/1."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer


async def probe(dut, div0, div1):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    dut.div0.value, dut.div1.value, dut.loop.value, dut.rxd_i.value = div0, div1, 1, 1
    dut.cts_i.value = dut.din_i.value = dut.we_i.value = dut.re_i.value = 0
    dut.rst.value = 0
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    for v in (0x12, 0x80, 0x5A, 0xE7):
        await FallingEdge(dut.clk)
        dut.din_i.value, dut.we_i.value = v, 1
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        dut.we_i.value = 0
    x4 = ce = toggles = rts = 0
    last = int(dut.txd_o.value)
    for _ in range(3000):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        x4 += int(dut.brg.sio_ce_x4.value)
        ce += int(dut.brg.sio_ce.value)
        t = int(dut.txd_o.value)
        toggles += t != last
        last = t
        rts = max(rts, int(dut.rts_o.value))
    print(f"PROBE div0={div0} div1={div1}: oversampling ticks={x4} bit ticks={ce} "
          f"txd_o toggles={toggles} rts_o ever high={rts} br_clr now={int(dut.brg.br_clr.value)}")


@cocotb.test()
async def probe_00(dut):
    await probe(dut, 0, 0)


@cocotb.test()
async def probe_50(dut):
    await probe(dut, 5, 0)


@cocotb.test()
async def probe_01(dut):
    await probe(dut, 0, 1)
