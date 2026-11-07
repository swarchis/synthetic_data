"""Scratch checks for the oc_ac97 spec review (reviewer 2, AC-link area)."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer


class Bench:
    def __init__(self, dut, half=2):
        self.dut = dut
        self.half = half
        self.left = half
        self.bclk = 0
        self.rst = 0
        self.wb = dict(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)
        self.sdata = 0
        self.log = []          # (cycle, bclk, cnt, sync, sdata_o)
        self.cyc = 0
        self.force_rise_with_release = None

    def drive(self):
        d = self.dut
        d.bit_clk_pad_i.value = self.bclk
        d.rst_i.value = self.rst
        d.sdata_pad_i.value = self.sdata
        d.dma_ack_i.value = 0
        d.wb_sel_i.value = 0xF
        for k, v in self.wb.items():
            getattr(d, k).value = v

    async def step(self, toggle=True):
        """one clk_i cycle: at the falling edge update inputs (bit clock toggles here), sample after 1 ns"""
        await FallingEdge(self.dut.clk_i)
        if toggle:
            self.left -= 1
            if self.left <= 0:
                self.bclk ^= 1
                self.left = self.half
        self.drive()
        await Timer(1, "ns")
        d = self.dut
        try:
            cnt = int(d.u2.cnt.value)
        except Exception:
            cnt = None
        self.log.append((self.cyc, self.bclk, cnt, str(d.sync_pad_o.value), str(d.sdata_pad_o.value)))
        self.cyc += 1

    async def wb_write(self, addr, data):
        self.wb.update(wb_cyc_i=1, wb_stb_i=1, wb_we_i=1, wb_addr_i=addr, wb_data_i=data)
        for _ in range(20):
            await self.step()       # drives the held request at this falling edge
            if str(self.dut.wb_ack_o.value) == "1":   # this cycle is the ACK cycle; request held through it
                break
        self.wb.update(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)

    async def wb_read(self, addr):
        self.wb.update(wb_cyc_i=1, wb_stb_i=1, wb_we_i=0, wb_addr_i=addr, wb_data_i=0)
        val = None
        for _ in range(20):
            await self.step()
            if str(self.dut.wb_ack_o.value) == "1":
                val = self.dut.wb_data_o.value
                break
        self.wb.update(wb_cyc_i=0, wb_stb_i=0, wb_we_i=0, wb_addr_i=0, wb_data_i=0)
        return val


def frames_from_log(log):
    """Group sdata_pad_o by frame: frame bit j is the value while cnt == (2 + j) mod 256 after a load.
    Returns list of (start_cycle, string of 256 chars) using the value seen in the bit-clock-high phase."""
    frames = []
    cur = None
    last_cnt = None
    for (cyc, b, cnt, sync, sd) in log:
        if cnt is None:
            continue
        if cnt != last_cnt:
            if cnt == 2:
                if cur is not None and len(cur[1]) == 256:
                    frames.append((cur[0], "".join(cur[1])))
                cur = (cyc, [])
            if cur is not None and len(cur[1]) < 256:
                cur[1].append(sd)
            last_cnt = cnt
    if cur is not None and len(cur[1]) == 256:
        frames.append((cur[0], "".join(cur[1])))
    return frames


def slot(frame_bits, k):
    if k == 0:
        return frame_bits[0:16]
    s = 16 + 20 * (k - 1)
    return frame_bits[s:s + 20]


@cocotb.test()
async def crac_data_reset(dut):
    """Spec: 'All registers below reset to 0' includes CRAC (data [15:0]). Slot 2 bits 19:4 = CRAC write data."""
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    b = Bench(dut, half=2)
    b.rst = 0
    b.drive()
    for _ in range(6):
        await b.step()
    b.rst = 1
    for _ in range(2 * 4 * 300 * 2):   # about 2 frames
        await b.step()
    fr = frames_from_log(b.log)
    dut._log.info(f"after power-up reset: {len(fr)} frames")
    for st, bits in fr[-2:]:
        dut._log.info(f"  frame@{st}: slot0={slot(bits,0)} slot1={slot(bits,1)} slot2={slot(bits,2)}")
    # write CRAC: write command (bit31=0), addr 0x12, data 0xABCD
    b.log.clear()
    await b.wb_write(0x10, 0x0012ABCD)
    for _ in range(2 * 4 * 300 * 2):
        await b.step()
    fr = frames_from_log(b.log)
    for st, bits in fr[-1:]:
        dut._log.info(f"after CRAC write: frame@{st}: slot1={slot(bits,1)} slot2={slot(bits,2)}")
    # apply reset (4 cycles) and observe again, with no further CRAC write
    b.log.clear()
    b.rst = 0
    for _ in range(4):
        await b.step()
    b.rst = 1
    for _ in range(2 * 4 * 300 * 3):
        await b.step()
    fr = frames_from_log(b.log)
    for st, bits in fr[-2:]:
        dut._log.info(f"after second reset: frame@{st}: slot0={slot(bits,0)} slot1={slot(bits,1)} slot2={slot(bits,2)}")
    v = await b.wb_read(0x10)
    dut._log.info(f"CRAC read after reset: {v}")
    dut._log.info(f"internal crac_dout_r after reset = {dut.u13.crac_dout_r.value}")


async def release_run(dut, phase):
    """Release reset at a falling clk_i edge where the bit clock does something defined by `phase`.
    Returns number of rising bit clock edges from the release instant to the first rising edge after which
    sync_pad_o = 1, and the counter value right after the release instant."""
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    b = Bench(dut, half=2)
    b.rst = 0
    b.drive()
    for _ in range(40):
        await b.step()
    # bring the bit clock to a known phase: wait until bclk == 0 and left == 1 (next toggle is a rise)
    while not (b.bclk == 0 and b.left == 1):
        await b.step()
    # now the next step() will make a rising edge. phase 0: release on that same step (same instant as rise)
    # phase 1: release one clk_i cycle later (no bit clock edge then)
    # phase -1: release one clk_i cycle earlier
    if phase == -1:
        # we are already one step before the rise; release on the current falling edge is not possible
        # without another step: do step (no toggle) with release, then continue
        pass
    events = []
    if phase == 0:
        b.rst = 1
        await b.step()     # rising edge + release at the same instant
    elif phase == 1:
        await b.step()     # rising edge during reset
        b.rst = 1
        await b.step()     # release, no edge (left was reset to 2, so this step only decrements)
    cnt_after = int(dut.u2.cnt.value)
    rises = 0
    prev_b = b.bclk
    for _ in range(200):
        await b.step()
        if b.bclk == 1 and prev_b == 0:
            rises += 1
            if str(dut.sync_pad_o.value) == "1":
                break
        prev_b = b.bclk
    return cnt_after, rises, b.cyc


@cocotb.test()
async def release_on_rising_edge(dut):
    cnt_after, rises, cyc = await release_run(dut, 0)
    dut._log.info(f"release at the same instant as a rising bit clock edge: counter right after = {cnt_after}, "
                  f"sync_pad_o first 1 after rising edge #{rises} following the release (cycle {cyc})")


@cocotb.test()
async def release_after_rising_edge(dut):
    cnt_after, rises, cyc = await release_run(dut, 1)
    dut._log.info(f"release one clk_i cycle after a rising bit clock edge: counter right after = {cnt_after}, "
                  f"sync_pad_o first 1 after rising edge #{rises} following the release (cycle {cyc})")
