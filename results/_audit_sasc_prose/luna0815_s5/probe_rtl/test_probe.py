"""Golden RTL probe: count the baud generator's internal ticks (brg.sio_ce_x4, brg.sio_ce) and txd_o activity
after an 8-cycle reset (same reset as the suite's start()), with one byte pushed and cts_i=0."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer


async def run(dut, div0, div1, n=5000):
    clk = cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    for k, v in dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0).items():
        getattr(dut, k).value = v
    dut.rst.value = 0
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    dut.din_i.value = 0xA6
    dut.we_i.value = 1
    await FallingEdge(dut.clk)
    dut.we_i.value = 0
    x4 = ce = txd_low = 0
    br_clr_seen = set()
    for _ in range(n):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        x4 += int(dut.brg.sio_ce_x4.value)
        ce += int(dut.brg.sio_ce.value)
        txd_low += int(dut.txd_o.value) == 0
        br_clr_seen.add(str(dut.brg.br_clr.value))
    dut._log.info(f"PROBE rtl div0={div0} div1={div1} cycles={n}: sio_ce_x4 pulses={x4} sio_ce pulses={ce} "
                  f"txd_o-low cycles={txd_low} br_clr values seen={sorted(br_clr_seen)}")
    clk.cancel()


@cocotb.test()
async def p00(dut):
    await run(dut, 0, 0)


@cocotb.test()
async def p50(dut):
    await run(dut, 5, 0)


@cocotb.test()
async def p02(dut):
    await run(dut, 0, 2)
