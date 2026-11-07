"""Golden RTL probe (my own code): with the suite's exact start() sequence (div0/div1 set, rst low for 8 rising
edges, released after the next falling edge), count brg.br_clr high cycles, rises of br_clr, sio_ce_x4 and sio_ce
pulses, and txd_o-low cycles over 3000 cycles with one byte queued and cts_i = 0."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer


async def run(dut, div0, div1, n=3000):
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
    hi = rises = x4 = ce = low = 0
    prev = None
    ce_cycles = []
    for c in range(n):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        b = str(dut.brg.br_clr.value)
        hi += b == "1"
        rises += prev == "0" and b == "1"
        prev = b
        x4 += str(dut.brg.sio_ce_x4.value) == "1"
        if str(dut.brg.sio_ce.value) == "1":
            ce += 1
            ce_cycles.append(c)
        low += str(dut.txd_o.value) == "0"
    gaps = sorted({b - a for a, b in zip(ce_cycles, ce_cycles[1:])})
    dut._log.info(f"PROBE div0={div0} div1={div1}: br_clr high {hi}/{n} cycles, br_clr rises {rises}, "
                  f"sio_ce_x4 {x4}, sio_ce {ce} (gaps {gaps}), txd_o-low cycles {low}")
    clk.cancel()


@cocotb.test()
async def p00(dut):
    await run(dut, 0, 0)


@cocotb.test()
async def p30(dut):
    await run(dut, 3, 0)


@cocotb.test()
async def p02(dut):
    await run(dut, 0, 2)


@cocotb.test()
async def p01(dut):
    await run(dut, 0, 1)
