"""Check the spec's receive alignment: received bit j is sdata_pad_i at the falling edge while cnt == 2 + j."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer


@cocotb.test()
async def rx_align(dut):
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    half = 2
    left = half
    bclk = 0
    dut.rst_i.value = 0
    for n in ("wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "dma_ack_i", "wb_sel_i", "sdata_pad_i"):
        getattr(dut, n).value = 0
    dut.bit_clk_pad_i.value = 0
    cyc = 0
    targets = [1, 2, 17, 18, 37, 38, 57, 58, 77, 78, 97, 98, 117, 118, 137, 138]
    results = {}
    # one target per frame: make sdata_pad_i = 1 only while the bit clock falls with cnt == target
    tgt_i = 0
    frames_seen = 0
    pending = None
    while tgt_i < len(targets) and cyc < 200000:
        await FallingEdge(dut.clk_i)
        cyc += 1
        if cyc == 6:
            dut.rst_i.value = 1
        left -= 1
        sd = 0
        if left <= 0:
            bclk ^= 1
            left = half
            if bclk == 0:   # falling bit clock edge now: sample register takes the NEW sdata (spec rule)
                cnt = int(dut.u2.cnt.value) if dut.u2.cnt.value.is_resolvable else None
                if cnt == targets[tgt_i] and pending is None:
                    sd = 1
                    pending = (targets[tgt_i], cyc)
        dut.bit_clk_pad_i.value = bclk
        dut.sdata_pad_i.value = sd
        await Timer(1, "ns")
        if pending is not None and cyc - pending[1] > 600:
            # read all slot latches
            vals = {}
            for name in ("slt0", "slt1", "slt2", "slt3", "slt4", "slt6"):
                v = getattr(dut.u1, name).value
                vals[name] = v.to_unsigned() if v.is_resolvable else str(v)
            hits = []
            for name, v in vals.items():
                if isinstance(v, int) and v:
                    hits.append(f"{name} bit {v.bit_length() - 1} (value {v:#x})")
            results[pending[0]] = hits
            dut._log.info(f"sdata=1 at falling edge with cnt={pending[0]}: latched in {hits}")
            pending = None
            tgt_i += 1
    def expect(t):
        j = t - 2
        if 0 <= j < 16:
            return f"slt0 bit {15 - j}"
        j -= 16
        k = j // 20 + 1
        b = 19 - j % 20
        return f"slt{k} bit {b}"
    for t in targets:
        dut._log.info(f"cnt={t}: spec says {expect(t)}; rtl {results.get(t)}")
