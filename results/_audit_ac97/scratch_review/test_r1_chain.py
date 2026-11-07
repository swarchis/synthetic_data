"""Write chain Q (selected) -> P (unselected, starts right after Q's ACK cycle) -> R (starts right after P's ACK cycle).
Inputs change at clk_i falling edges; the master holds each transfer until it sees ACK (max 8 cycles)."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge


def val(s):
    v = s.value
    return int(v) if v.is_resolvable else None


async def run_chain(dut, r_adr, r_dat):
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    for n in ["wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i", "dma_ack_i", "bit_clk_pad_i",
              "sdata_pad_i"]:
        getattr(dut, n).value = 0
    dut.rst_i.value = 0
    await FallingEdge(dut.clk_i)
    bclk, left = 0, 2

    async def cyc(cyc_, stb, we, adr, dat):
        nonlocal bclk, left
        left -= 1
        if left <= 0:
            bclk ^= 1
            left = 2
        dut.bit_clk_pad_i.value = bclk
        dut.wb_cyc_i.value, dut.wb_stb_i.value, dut.wb_we_i.value = cyc_, stb, we
        dut.wb_addr_i.value, dut.wb_data_i.value = adr, dat
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
        return val(dut.wb_ack_o)      # ACK value during the cycle that starts now (registered at the rising edge)

    for _ in range(4):
        await cyc(0, 0, 0, 0, 0)
    dut.rst_i.value = 1
    for _ in range(260):              # let ac97_reset_pad_o_ go high (~200 cycles)
        await cyc(0, 0, 0, 0, 0)
    pad0 = val(dut.ac97_reset_pad_o_)

    async def transfer(name, adr, dat):
        # returns the cycle number (1-based) of the transfer in which ACK was high, or None
        for k in range(1, 9):
            # drive this cycle; ACK for this cycle is visible after the rising edge that starts it,
            # so sample ACK as it is during the cycle we are driving
            ack_now = val(dut.wb_ack_o)
            if k > 1 and ack_prev_cycle[0] == 1:
                pass
            a = await cyc(1, 1, 1, adr, dat)
            # a = ACK during the NEXT cycle (k+1)
            if a == 1:
                await cyc(1, 1, 1, adr, dat)   # hold through the ACK cycle (k+1)
                dut._log.info(f"{name}: adr={hex(adr)} ACK in its cycle {k + 1}")
                return k + 1
        dut._log.info(f"{name}: adr={hex(adr)} no ACK within 8 cycles (master gives up)")
        return None

    ack_prev_cycle = [0]
    await transfer("Q (selected)", 0x04, 0x00000000)
    await transfer("P (unselected, right after Q's ACK cycle)", 0x20000000, 0x00000000)
    await transfer("R (right after P's ACK cycle)", r_adr, r_dat)
    for _ in range(5):
        await cyc(0, 0, 0, 0, 0)
    dut._log.info(f"ac97_reset_pad_o_ before chain = {pad0}, after R = {val(dut.ac97_reset_pad_o_)} "
                  f"(R data bit 0 = {r_dat & 1})")


@cocotb.test()
async def chain_R_unselected_csr_cold_reset(dut):
    await run_chain(dut, 0x20000000, 0x00000001)


@cocotb.test()
async def chain_R_selected(dut):
    await run_chain(dut, 0x04, 0x00000000)
