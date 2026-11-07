import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer


async def bitclk(dut, log):
    # bit clock toggles every 2 falling clk_i edges, like a typical hand-written codec model
    n = 0
    while True:
        await FallingEdge(dut.clk_i)
        n += 1
        if n % 2 == 0:
            dut.bit_clk_pad_i.value = 1 - int(dut.bit_clk_pad_i.value)
            log.append(("bclk", n, 1 - int(dut.bit_clk_pad_i.value)))


@cocotb.test()
async def release_on_rising_bit_edge(dut):
    for s in ("wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i", "dma_ack_i", "sdata_pad_i"):
        getattr(dut, s).value = 0
    dut.bit_clk_pad_i.value = 0
    dut.rst_i.value = 1
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    log = []
    cocotb.start_soon(bitclk(dut, log))
    await FallingEdge(dut.clk_i)          # falling edge 1
    dut.rst_i.value = 0
    for k in range(2, 10):
        await FallingEdge(dut.clk_i)      # falling edges 2..9
    await FallingEdge(dut.clk_i)          # falling edge 10: the bit clock coroutine raises bit_clk here
    dut.rst_i.value = 1
    await Timer(1, "ns")
    dut._log.info(f"after release at falling edge 10: bit_clk={int(dut.bit_clk_pad_i.value)} cnt={int(dut.u2.cnt.value)}")
    for k in range(12):
        await FallingEdge(dut.clk_i)
        await Timer(1, "ns")
        dut._log.info(f"edge {11+k}: bit_clk={int(dut.bit_clk_pad_i.value)} cnt={int(dut.u2.cnt.value)} sync_pad_o={int(dut.sync_pad_o.value)}")
