"""Reset release coinciding with a rising bit clock edge: does the frame counter count that edge?
Drives inputs at clk_i falling edges exactly like scripts/diff_test.py (bit clock half=1, reset 4 cycles)."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


async def run(dut, reset_cycles, label):
    for n in ("rst_i", "wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i",
              "dma_ack_i", "bit_clk_pad_i", "sdata_pad_i"):
        getattr(dut, n).value = 0
    await FallingEdge(dut.clk_i)
    bclk = 0
    rel_cycle = None
    rises = 0
    log = []
    for cyc in range(40):
        in_reset = cyc < reset_cycles
        dut.rst_i.value = 0 if in_reset else 1
        bclk ^= 1                       # half = 1: toggles every clk_i cycle (first value 1)
        dut.bit_clk_pad_i.value = bclk
        await ReadOnly()
        if not in_reset and rel_cycle is None:
            rel_cycle = cyc
        if bclk == 1 and rel_cycle is not None:
            rises += 1                  # rising bit clock edges at or after the release (release edge = 1)
        log.append((cyc, int(dut.rst_i.value), bclk, int(dut.u2.cnt.value), int(dut.sync_pad_o.value)))
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
    first_sync = next(c for c, r, b, cnt, s in log if s == 1 and c >= reset_cycles)
    dut._log.info(f"[{label}] release at cycle {rel_cycle} (bit clock rises at that same instant: "
                  f"{log[rel_cycle][2] == 1})")
    for row in log[reset_cycles - 2: reset_cycles + 8]:
        dut._log.info(f"[{label}] cyc={row[0]} rst_i={row[1]} bit_clk={row[2]} cnt(after)={row[3]} sync_pad_o={row[4]}")
    dut._log.info(f"[{label}] sync_pad_o first high in cycle {first_sync}")


@cocotb.test()
async def release_on_rising_edge(dut):
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    await run(dut, 4, "release coincides with bit rise")


@cocotb.test()
async def release_on_falling_edge(dut):
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    await run(dut, 5, "release coincides with bit fall")
