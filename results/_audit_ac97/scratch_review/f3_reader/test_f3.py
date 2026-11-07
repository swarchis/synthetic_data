"""F3 check: reset release at the same instant as a rising bit clock edge.
Inputs change only at clk_i falling edges (like scripts/diff_test.py)."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


async def run(dut, rel_cycle, rst_first, label):
    for n in ("wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i",
              "dma_ack_i", "bit_clk_pad_i", "sdata_pad_i"):
        getattr(dut, n).value = 0
    await FallingEdge(dut.clk_i)
    b = 0
    rows = []
    for cyc in range(24):
        r = 0 if cyc < rel_cycle else 1
        b ^= 1                                   # bit clock half period 1: rises at cycles 0, 2, 4, ...
        if rst_first:
            dut.rst_i.value = r; dut.bit_clk_pad_i.value = b
        else:
            dut.bit_clk_pad_i.value = b; dut.rst_i.value = r
        await ReadOnly()
        iv = lambda v: int(v) if v.is_resolvable else -1
        rows.append((cyc, r, b, iv(dut.u2.cnt.value), iv(dut.sync_pad_o.value), iv(dut.suspended_o.value)))
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
    for row in rows[:14]:
        dut._log.info(f"[{label}] cyc={row[0]:2d} rst_i={row[1]} bclk={row[2]} cnt_after={row[3]:3d} sync={row[4]} susp={row[5]}")
    first = next(c for c, r, bb, cnt, s, su in rows if s == 1 and c >= rel_cycle)
    dut._log.info(f"[{label}] RESULT release cycle {rel_cycle}: first sync_pad_o=1 in cycle {first}")


@cocotb.test()
async def rel_on_rise_rst_first(dut):
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    await run(dut, 4, True, "rise/rst-first")


@cocotb.test()
async def rel_on_rise_bclk_first(dut):
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    await run(dut, 4, False, "rise/bclk-first")


@cocotb.test()
async def rel_on_fall(dut):
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    await run(dut, 5, True, "fall")


@cocotb.test()
async def rel_written_from_bclk_edge_callback(dut):
    """Same time step, but rst_i is written from a coroutine woken by the bit clock's rising edge."""
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    for n in ("wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i",
              "dma_ack_i", "bit_clk_pad_i", "sdata_pad_i"):
        getattr(dut, n).value = 0
    dut.rst_i.value = 0
    await FallingEdge(dut.clk_i)

    async def releaser():
        for _ in range(3):                       # third rising bit clock edge = cycle 4
            await RisingEdge(dut.bit_clk_pad_i)
        dut.rst_i.value = 1
    cocotb.start_soon(releaser())
    b = 0
    rows = []
    iv = lambda v: int(v) if v.is_resolvable else -1
    for cyc in range(14):
        b ^= 1
        dut.bit_clk_pad_i.value = b
        await ReadOnly()
        rows.append((cyc, iv(dut.rst_i.value), b, iv(dut.u2.cnt.value), iv(dut.sync_pad_o.value)))
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
    for row in rows:
        dut._log.info(f"[bclk-callback] cyc={row[0]:2d} rst_i={row[1]} bclk={row[2]} cnt_after={row[3]:3d} sync={row[4]}")
