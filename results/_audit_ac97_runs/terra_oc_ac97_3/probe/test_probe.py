# Audit probe (auditor-written, not model code): replays the model's serial_output_fifo
# stimulus exactly and logs internal state per bit-clock cycle.
import cocotb
from cocotb.triggers import Timer


def s(h):
    try:
        return str(h.value)
    except Exception as e:  # noqa
        return "?"


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def tick(self, count=1):
        for unused in range(count):
            await Timer(5, unit="ns")
            self.dut.clk_i.value = 1
            await Timer(1, unit="ns")
            await Timer(4, unit="ns")
            self.dut.clk_i.value = 0

    async def start(self):
        d = self.dut
        d.clk_i.value = 0
        d.rst_i.value = 0
        d.wb_data_i.value = 0
        d.wb_addr_i.value = 0
        d.wb_sel_i.value = 0
        d.wb_we_i.value = 0
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        d.dma_ack_i.value = 0
        d.bit_clk_pad_i.value = 0
        d.sdata_pad_i.value = 0
        await self.tick(8)
        d.rst_i.value = 1

    async def idle(self, count=3):
        d = self.dut
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        d.wb_we_i.value = 0
        await self.tick(count)

    async def write(self, address, data, sel=15):
        d = self.dut
        d.wb_addr_i.value = address
        d.wb_data_i.value = data
        d.wb_sel_i.value = sel
        d.wb_we_i.value = 1
        d.wb_cyc_i.value = 1
        d.wb_stb_i.value = 1
        await self.tick()
        await self.tick()
        await self.tick()
        await self.idle()


def state(dut):
    f = dut.u14.u0
    q = dut.u3
    return (f"cnt={s(dut.u2.cnt)} ld={s(dut.u2.ld)} sync={s(dut.sync_pad_o)} sd={s(dut.sdata_pad_o)} "
            f"vs={s(dut.valid_s)} susp={s(dut.suspended_o)} rdy={s(dut.in_slt0)[0]} "
            f"fe_r={s(f.full_empty_r)} en_l={s(f.en_out_l)} en_l2={s(f.en_out_l2)} "
            f"wp={s(q.wp)} rp={s(q.rp)} empty={s(q.empty)} dout={s(q.dout)} "
            f"tag={s(dut.out_slt0)} crac_wr={s(dut.u15.crac_wr)}")


@cocotb.test()
async def probe_serial(dut):
    b = Bench(dut)
    await b.start()
    await b.idle(8)
    await b.write(0x10, 0x002a5ac3)
    await b.write(0x04, 0x00000001)
    words = [0x24681357, 0xabcd9876, 0x55aaaa55, 0xfedc0123]
    for word in words:
        await b.write(0x20, word)
    dut._log.info("before bit clock: " + state(dut))

    previous_sync = 0
    position = 0
    current = None
    frames = []
    nframe = 0
    for it in range(256 * 13 + 300):
        dut.bit_clk_pad_i.value = 1
        await b.tick(2)
        sync = int(dut.sync_pad_o.value)
        data = dut.sdata_pad_o.value
        if current is not None:
            position += 1
            if position <= 256:
                current.append(str(data))
        if sync and not previous_sync:
            if current is not None:
                frames.append("".join(current))
                if len(frames) == 12:
                    break
            current = []
            position = 0
            nframe += 1
        previous_sync = sync
        if it < 30 or (position < 4) or position in (55, 56, 57, 58, 59, 60, 61, 62, 63) or position >= 250:
            dut._log.info(f"it={it} frame={nframe} pos={position} " + state(dut))
        input_bit = 1 if current is not None and position == 1 else 0
        dut.sdata_pad_i.value = input_bit
        dut.bit_clk_pad_i.value = 0
        await b.tick(2)

    for i, fr in enumerate(frames):
        tag, s1, s2, s3 = fr[:16], fr[16:36], fr[36:56], fr[56:76]
        s3v = int(s3, 2) if set(s3) <= set("01") else s3
        dut._log.info(f"frame{i+1}: tag={tag} slot1={s1} slot2={s2} slot3={s3v if isinstance(s3v, str) else hex(s3v)} "
                      f"slot5zero={set(fr[96:116])} slot10-12={set(fr[196:256])} other={set(fr[76:96])}{set(fr[116:196])}")


@cocotb.test()
async def probe_window1(dut):
    """Same stimulus; log o3 handshake at every clk edge around frame 1's first valid window."""
    b = Bench(dut)
    await b.start()
    await b.idle(8)
    await b.write(0x10, 0x002a5ac3)
    await b.write(0x04, 0x00000001)
    for word in [0x24681357, 0xabcd9876, 0x55aaaa55, 0xfedc0123]:
        await b.write(0x20, word)
    f = dut.u14.u0
    q = dut.u3
    for it in range(70):
        for half in (1, 0):
            if half == 0:
                # model's stimulus: sdata_pad_i changes together with the falling edge; 1 only at it == 3
                dut.sdata_pad_i.value = 1 if it == 3 else 0
            dut.bit_clk_pad_i.value = half
            for t in range(2):
                await b.tick(1)
                if it >= 56 or it < 4 or 18 <= it <= 22:
                    dut._log.info(f"it={it} bclk={half} t={t} cnt={s(dut.u2.cnt)} valid={s(dut.u2.valid)} vs={s(dut.valid_s)} "
                                  f"rdy={s(dut.in_slt0)[0]} fe_r={s(f.full_empty_r)} en_l={s(f.en_out_l)} en_l2={s(f.en_out_l2)} "
                                  f"re={s(dut.o3_re)} rp={s(q.rp)} dout={s(q.dout)}")


@cocotb.test()
async def probe_concrete(dut):
    """Replace X power-up values of o3's handshake inputs with every concrete 0/1 combination
    (valid + its synchronizer, fe_r, received slot0 bit15, en_l, en_l2), replay the model's
    serial_output_fifo stimulus, and report tag bit 12 and slot 3 of frames 1-3."""
    from itertools import product
    f = dut.u14.u0
    q = dut.u3
    results = []
    for u, fr, r, v, w in product([0, 1], repeat=5):
        dut.u2.valid.value = u
        dut.valid_s1.value = u
        dut.valid_s.value = u
        f.full_empty_r.value = fr
        dut.u1.slt0.value = r << 15
        f.en_out_l.value = v
        f.en_out_l2.value = w
        await Timer(1, unit="ns")
        b = Bench(dut)
        await b.start()
        await b.idle(8)
        await b.write(0x10, 0x002a5ac3)
        await b.write(0x04, 0x00000001)
        for word in [0x24681357, 0xabcd9876, 0x55aaaa55, 0xfedc0123]:
            await b.write(0x20, word)
        rp_before = s(q.rp)
        previous_sync, position, current, frames = 0, 0, None, []
        for it in range(256 * 4 + 50):
            dut.bit_clk_pad_i.value = 1
            await b.tick(2)
            sync = int(dut.sync_pad_o.value)
            data = str(dut.sdata_pad_o.value)
            if current is not None:
                position += 1
                if position <= 256:
                    current.append(data)
            if sync and not previous_sync:
                if current is not None:
                    frames.append("".join(current))
                    if len(frames) == 3:
                        break
                current, position = [], 0
            previous_sync = sync
            dut.sdata_pad_i.value = 1 if current is not None and position == 1 else 0
            dut.bit_clk_pad_i.value = 0
            await b.tick(2)
        desc = []
        for fr_bits in frames:
            s3 = fr_bits[56:76]
            desc.append(f"t12={fr_bits[3]} s3={hex(int(s3, 2)) if set(s3) <= set('01') else s3}")
        line = f"valid={u} fe_r={fr} ready={r} en_l={v} en_l2={w} | rp_before_bitclk={rp_before} | " + " ; ".join(desc)
        results.append(line)
        dut._log.info("CONCRETE " + line)
        # stop the bit clock long enough for the next iteration to see a suspended link
        await b.tick(60)
