"""Reviewer-1 scratch checks for oc_ac97 spec (frame timing / transmit / reset interactions).
Inputs change only on clk_i falling edges (like the hidden checker); the bit clock is made from clk_i."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer


def val(sig):
    x = sig.value
    return int(x) if x.is_resolvable else None


class TB:
    def __init__(s, dut, half=2):
        s.d = dut
        s.half = half
        s.left = half
        s.bclk = 0
        s.hold = False
        s.rst = 0
        s.sdata = 0
        s.bus = dict(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)

    async def start(s):
        d = s.d
        for n in ["wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i", "dma_ack_i",
                  "sdata_pad_i", "bit_clk_pad_i"]:
            getattr(d, n).value = 0
        d.rst_i.value = 0
        cocotb.start_soon(Clock(d.clk_i, 10, "ns").start())
        await FallingEdge(d.clk_i)

    def next_rises(s):
        return (not s.hold) and s.left == 1 and s.bclk == 0

    def next_toggles(s):
        return (not s.hold) and s.left == 1

    async def step(s, rst=None):
        """next clk_i falling edge: apply bit clock change, rst_i, bus and sdata together."""
        await FallingEdge(s.d.clk_i)
        rose = False
        if not s.hold:
            s.left -= 1
            if s.left == 0:
                s.bclk ^= 1
                s.left = s.half
                rose = s.bclk == 1
        if rst is not None:
            s.rst = rst
        s.d.bit_clk_pad_i.value = s.bclk
        s.d.rst_i.value = s.rst
        s.d.sdata_pad_i.value = s.sdata
        for k, v in s.bus.items():
            getattr(s.d, k).value = v
        await Timer(1, "ns")
        return rose

    async def wb(s, addr, data=0, we=1):
        s.bus = dict(wb_cyc_i=1, wb_stb_i=1, wb_we_i=we, wb_addr_i=addr, wb_data_i=data)
        rd = None
        for _ in range(20):
            await s.step()
            if val(s.d.wb_ack_o) == 1:
                rd = val(s.d.wb_data_o)
                break
        s.bus = dict(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)
        return rd

    async def capture_frame(s):
        """bits of the next transmitted frame: sdata_pad_o after each rising edge, from the one after the load."""
        while True:
            rose = await s.step()
            if rose and val(s.d.u2.cnt) == 2:
                break
        bits = [val(s.d.sdata_pad_o)]
        while len(bits) < 256:
            if await s.step():
                bits.append(val(s.d.sdata_pad_o))
        return bits


def field(bits, lo, n):
    seg = bits[lo:lo + n]
    if any(b is None for b in seg):
        return "X:" + "".join("x" if b is None else str(b) for b in seg)
    v = 0
    for b in seg:
        v = (v << 1) | b
    return hex(v)


@cocotb.test()
async def crac_write_data_after_reset(dut):
    tb = TB(dut, half=2)
    await tb.start()
    for _ in range(6):
        await tb.step(rst=0)
    while tb.next_toggles():          # release on a cycle with no bit clock edge
        await tb.step(rst=0)
    await tb.step(rst=1)
    f = await tb.capture_frame()
    dut._log.info(f"after initial reset, no CRAC write: slot1={field(f, 16, 20)} slot2[19:4]={field(f, 36, 16)}")
    rd = await tb.wb(0x10, 0x0000ABCD, we=1)     # CRAC: write command, addr 0, data 0xABCD
    for _ in range(4):
        await tb.step()
    f = await tb.capture_frame()
    dut._log.info(f"after CRAC write 0x0000ABCD: tag={field(f, 0, 16)} slot1={field(f, 16, 20)} "
                  f"slot2[19:4]={field(f, 36, 16)} crac_dout_r={hex(val(dut.u13.crac_dout_r))}")
    # reset for 3 cycles, starting and ending on cycles without a bit clock edge
    while tb.next_toggles():
        await tb.step()
    await tb.step(rst=0)
    await tb.step(rst=0)
    while tb.next_toggles():
        await tb.step(rst=0)
    await tb.step(rst=1)
    rdv = await tb.wb(0x10, 0, we=0)      # read CRAC: readable part
    dut._log.info(f"CRAC read after reset = {hex(rdv) if rdv is not None else None}")
    f = await tb.capture_frame()
    dut._log.info(f"after reset: tag={field(f, 0, 16)} slot1={field(f, 16, 20)} slot2[19:4]={field(f, 36, 16)} "
                  f"crac_dout_r={hex(val(dut.u13.crac_dout_r))} crac_r={hex(val(dut.u13.crac_r))}")


async def release_and_watch(dut, coincide):
    tb = TB(dut, half=2)
    await tb.start()
    for _ in range(8):
        await tb.step(rst=0)
    if coincide:
        while not tb.next_rises():
            await tb.step(rst=0)
    else:
        while not (tb.left == 2 and tb.bclk == 0):   # release; the rise comes one step later
            await tb.step(rst=0)
    rose = await tb.step(rst=1)
    dut._log.info(f"coincide={coincide}: release step had rising edge={rose}, cnt after = {val(dut.u2.cnt)}")
    trace = []
    n_rise = 0
    for _ in range(40):
        r = await tb.step()
        if r:
            n_rise += 1
            trace.append((n_rise, val(dut.u2.cnt), val(dut.sync_pad_o), val(dut.u2.ld)))
    first_sync = next(n for n, c, sy, ld in trace if sy == 1)
    dut._log.info(f"coincide={coincide}: rising edges after release until sync_pad_o=1: {first_sync}; "
                  f"trace(n, cnt, sync, ld)={trace[:6]}")


@cocotb.test()
async def reset_release_on_rising_edge(dut):
    await release_and_watch(dut, True)


@cocotb.test()
async def reset_release_before_rising_edge(dut):
    await release_and_watch(dut, False)
