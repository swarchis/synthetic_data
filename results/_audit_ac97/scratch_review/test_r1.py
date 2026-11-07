"""Reviewer-1 checks on the golden ac97_top (port-level stimulus applied like diff_test.py:
every input written in one callback at the clk_i falling edge, rst_i first, then bit_clk_pad_i)."""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


def val(sig):
    v = sig.value
    return int(v) if v.is_resolvable else None


class Bench:
    def __init__(self, dut, half=2, order="rst_first"):
        self.dut, self.half, self.order = dut, half, order
        self.rst = 0
        self.bclk = 0
        self.left = half
        self.bclk_run = True
        self.wb = dict(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)
        self.log = []          # (cycle, cnt, sdata_pad_o, sync_pad_o, bclk) sampled before each input change
        self.cycle = 0

    async def start(self):
        d = self.dut
        cocotb.start_soon(Clock(d.clk_i, 10, "ns").start())
        for n in ["wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i", "dma_ack_i",
                  "bit_clk_pad_i", "sdata_pad_i"]:
            getattr(d, n).value = 0
        d.rst_i.value = 0
        await FallingEdge(d.clk_i)

    def next_bclk(self, force_rise=None):
        if self.bclk_run:
            self.left -= 1
            if self.left <= 0:
                self.bclk ^= 1
                self.left = self.half
        return self.bclk

    async def step(self, rst=None):
        """one clk_i cycle: sample, then apply inputs at this falling edge, then wait for the next falling edge"""
        d = self.dut
        self.log.append((self.cycle, val(d.u2.cnt), val(d.sdata_pad_o), val(d.sync_pad_o), self.bclk,
                         val(d.ac97_reset_pad_o_), val(d.wb_ack_o), val(d.wb_data_o)))
        if rst is not None:
            self.rst = rst
        prev = self.bclk
        b = self.next_bclk()
        if self.order == "rst_first":
            d.rst_i.value = self.rst
            d.bit_clk_pad_i.value = b
        else:
            d.bit_clk_pad_i.value = b
            d.rst_i.value = self.rst
        d.sdata_pad_i.value = 0
        for k, v in self.wb.items():
            getattr(d, k).value = v
        self.cycle += 1
        await RisingEdge(d.clk_i)
        await FallingEdge(d.clk_i)
        return (b == 1 and prev == 0)

    async def wb_write(self, adr, data):
        self.wb = dict(wb_cyc_i=1, wb_stb_i=1, wb_we_i=1, wb_addr_i=adr, wb_data_i=data)
        for _ in range(10):
            await self.step()
            if val(self.dut.wb_ack_o) == 1:
                await self.step()      # the ACK cycle
                break
        self.wb = dict(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)
        await self.step()

    async def wb_read(self, adr):
        self.wb = dict(wb_cyc_i=1, wb_stb_i=1, wb_we_i=0, wb_addr_i=adr, wb_data_i=0)
        got = None
        for _ in range(10):
            await self.step()
            if val(self.dut.wb_ack_o) == 1:
                got = val(self.dut.wb_data_o)
                await self.step()
                break
        self.wb = dict(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)
        await self.step()
        return got

    def frames_slot2(self, since):
        """slot 2 bits 19:4 of each complete frame seen after log index `since` (bit j on sdata while cnt = 2 + j)"""
        out, cur, last = [], {}, None
        for (_, cnt, sdo, *_r) in self.log[since:]:
            if cnt is None:
                continue
            if 38 <= cnt <= 53:
                cur[cnt] = sdo
            if last is not None and last == 53 and cnt != 53:
                if len(cur) == 16:
                    v = 0
                    for c in range(38, 54):
                        b = cur[c]
                        v = (v << 1) | (b if b is not None else 0)
                    xs = sum(1 for c in range(38, 54) if cur[c] is None)
                    out.append((hex(v), f"{xs} X bits"))
                cur = {}
            last = cnt
        return out


@cocotb.test()
async def crac_write_data_reset(dut):
    """CRAC write data [15:0] (slot 2 bits 19:4) across power-up and a later reset"""
    b = Bench(dut)
    await b.start()
    for _ in range(4):
        await b.step(rst=0)
    await b.step(rst=1)
    i0 = len(b.log)
    for _ in range(1400):
        await b.step()
    dut._log.info(f"power-up, no CRAC write yet: slot2[19:4] per frame = {b.frames_slot2(i0)}")
    await b.wb_write(0x10, 0x0000ABCD)          # CRAC: bit31=0 (codec write), addr 0, data 0xABCD
    i1 = len(b.log)
    for _ in range(1400):
        await b.step()
    dut._log.info(f"after CRAC write 0xABCD: slot2[19:4] per frame = {b.frames_slot2(i1)}")
    # reset for 2 cycles, like a random reset of the hidden checker
    for _ in range(2):
        await b.step(rst=0)
    await b.step(rst=1)
    rd = await b.wb_read(0x10)
    dut._log.info(f"CRAC read after reset = {hex(rd) if rd is not None else None} "
                  f"(crac_r={val(dut.u13.crac_r)}, crac_dout_r={hex(val(dut.u13.crac_dout_r))})")
    i2 = len(b.log)
    for _ in range(1400):
        await b.step()
    dut._log.info(f"after 2-cycle reset (no new CRAC write): slot2[19:4] per frame = {b.frames_slot2(i2)}")


async def release_test(dut, order, coincide):
    b = Bench(dut, half=2, order=order)
    await b.start()
    for _ in range(3):
        await b.step(rst=0)
    await b.step(rst=1)
    for _ in range(300):
        await b.step()
    # enter reset, then release on a falling edge where the bit clock rises (coincide) or does not
    await b.step(rst=0)
    for _ in range(6):
        await b.step()
    # advance until the NEXT step's bit clock change is a rise (coincide) or the step after (not)
    while True:
        # predict the next bclk value without disturbing: left-1 <= 0 -> toggle
        will_toggle = (b.left - 1) <= 0
        rises_next = will_toggle and b.bclk == 0
        if coincide and rises_next:
            break
        if not coincide and (b.left - 1) <= 0 and b.bclk == 1:   # next step is a FALL; rise comes 2 steps later
            break
        await b.step()
    rose = await b.step(rst=1)       # release here
    cnt_after = val(dut.u2.cnt)
    # count rising bit-clock edges from the release step until sync_pad_o rises
    rises = 1 if rose else 0
    for _ in range(40):
        if val(dut.sync_pad_o) == 1:
            break
        r = await b.step()
        rises += 1 if r else 0
    dut._log.info(f"order={order} release_coincides_with_rising_bclk={rose}: frame counter right after the "
                  f"release edge = {cnt_after}; sync_pad_o first rises after rising bclk edge #{rises} "
                  f"(counting the release edge as #1 when it is a rise)")


@cocotb.test()
async def release_rst_first_coincide(dut):
    await release_test(dut, "rst_first", True)


@cocotb.test()
async def release_bclk_first_coincide(dut):
    await release_test(dut, "bclk_first", True)


@cocotb.test()
async def release_not_coincide(dut):
    await release_test(dut, "rst_first", False)
