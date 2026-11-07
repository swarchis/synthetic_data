import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from random import Random


class Link:
    def __init__(self, dut, slot0=0, slot1=0, slot2=0,
                 slot3=0, slot4=0, slot6=0):
        self.dut = dut
        self.running = True
        self.c = 255
        self.frames = []
        self.current = None
        bits = []
        for value, width in (
            (slot0, 16), (slot1, 20), (slot2, 20),
            (slot3, 20), (slot4, 20), (0, 20),
            (slot6, 20), (0, 20), (0, 20), (0, 20),
            (0, 20), (0, 20), (0, 20)
        ):
            for shift in range(width - 1, -1, -1):
                bits.append((value >> shift) & 1)
        self.input_bits = bits

    async def run(self):
        dut = self.dut
        await Timer(2, unit="ns")
        while True:
            if self.running:
                if int(dut.rst_i.value) == 0:
                    self.c = 255
                    self.current = None
                elif int(dut.suspended_o.value):
                    self.c = 255
                    self.current = None
                else:
                    self.c = (self.c + 1) & 255
                dut.bit_clk_pad_i.value = 1
                await Timer(1, unit="ns")
                if self.c == 2:
                    self.current = []
                if self.current is not None:
                    self.current.append(str(dut.sdata_pad_o.value))
                    if len(self.current) == 256:
                        self.frames.append(self.current)
                        self.current = None
                await Timer(39, unit="ns")
                dut.sdata_pad_i.value = self.input_bits[(self.c - 2) & 255]
                dut.bit_clk_pad_i.value = 0
                await Timer(40, unit="ns")
            else:
                dut.bit_clk_pad_i.value = 0
                await Timer(80, unit="ns")


async def cycles(dut, count):
    for _ in range(count):
        await RisingEdge(dut.clk_i)
    await Timer(1, unit="ns")


async def start(dut, slot0=0, slot1=0, slot2=0,
                slot3=0, slot4=0, slot6=0):
    dut.clk_i.value = 0
    dut.rst_i.value = 0
    dut.wb_data_i.value = 0
    dut.wb_addr_i.value = 0
    dut.wb_sel_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.dma_ack_i.value = 0
    dut.bit_clk_pad_i.value = 0
    dut.sdata_pad_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, 10, unit="ns").start())
    link = Link(dut, slot0, slot1, slot2, slot3, slot4, slot6)
    cocotb.start_soon(link.run())
    await cycles(dut, 16)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    return link


async def wb_access(dut, address, write=False, data=0, sel=15):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = sel
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    await RisingEdge(dut.clk_i)
    await Timer(1, unit="ns")
    assert int(dut.wb_ack_o.value) == 0
    assert int(dut.wb_err_o.value) == 0

    await RisingEdge(dut.clk_i)
    await Timer(1, unit="ns")
    assert int(dut.wb_ack_o.value) == 1
    assert int(dut.wb_err_o.value) == 0
    result = None
    if not write:
        result = int(dut.wb_data_o.value)

    # Effects delayed until the edge ending the ACK cycle.
    await RisingEdge(dut.clk_i)
    await Timer(1, unit="ns")
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await cycles(dut, 2)
    return result


async def wb_write(dut, address, data, sel=15):
    await wb_access(dut, address, True, data, sel)


async def wb_read(dut, address):
    return await wb_access(dut, address)


async def wait_frames(link, count):
    target = len(link.frames) + count
    for _ in range(count * 300 + 300):
        if len(link.frames) >= target:
            return
        await Timer(100, unit="ns")
    assert False, "AC-link frames did not arrive"


def field(frame, start, width):
    return int("".join(frame[start:start + width]), 2)


from cocotb.triggers import ReadOnly
from cocotb.utils import get_sim_time


def sv(h):
    s = str(h.value)
    try:
        return hex(int(s, 2))
    except ValueError:
        return s


async def probe_in(dut):
    hs = dut.u14.u6
    f = dut.u9
    dut._log.info(f"START t={get_sim_time('ns')} in_slt0={sv(dut.u1.slt0)} in_slt3={sv(dut.u1.slt3)} in_slt4={sv(dut.u1.slt4)} in_slt6={sv(dut.u1.slt6)} en_l={hs.en_out_l.value} fe_r={hs.full_empty_r.value} in_valid_s={dut.in_valid_s.value} cnt={sv(dut.u2.cnt)}")
    prev_en = None
    while True:
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        en = str(dut.u13.ic0_cfg.value) if False else str(dut.ic0_cfg.value)
        if en != prev_en:
            dut._log.info(f"ICC i3 cfg -> {en} t={get_sim_time('ns')} in_valid_s={dut.in_valid_s.value} rst_i={dut.rst_i.value} cnt={sv(dut.u2.cnt)} in_slt0={sv(dut.u1.slt0)}")
            prev_en = en
        for name, ff, slot in (("i3", dut.u9, dut.u1.slt3), ("i4", dut.u10, dut.u1.slt4), ("i6", dut.u11, dut.u1.slt6)):
            if str(ff.we.value) == "1":
                dut._log.info(f"{name} WRITE t={get_sim_time('ns')} cnt={sv(dut.u2.cnt)} wp={sv(ff.wp)} din={sv(slot)} in_slt0={sv(dut.u1.slt0)} in_valid_s={dut.in_valid_s.value}")


@cocotb.test()
async def registers_and_bus(dut):
    await start(dut)
    await cycles(dut, 8)

    for address in (0, 4, 8, 12, 16, 20, 24):
        assert await wb_read(dut, address) == 0

    rng = Random(731)
    masks = (0xffffffff, 0xffff, 0xffffff, 0x1fffffff)
    addresses = (4, 8, 12, 20)
    for _ in range(12):
        for address, mask in zip(addresses, masks):
            value = rng.getrandbits(32)
            sel = rng.randrange(16)
            alias = address | 0x01234000 | rng.randrange(4)
            await wb_write(dut, alias, value, sel)
            assert await wb_read(dut, address) == (value & mask)

    await wb_write(dut, 4, 0x93a65c27)
    assert await wb_read(dut, 4) == 0x93a65c27
    # Word 7 retains the most recently selected register read value.
    assert await wb_read(dut, 0x1c) == 0x93a65c27
    # Other non-FIFO addresses use the low three word-address bits.
    assert await wb_read(dut, 0x24) == 0x93a65c27

    await wb_write(dut, 16, 0xffd5b678)
    assert await wb_read(dut, 16) == 0x80550000

    # An unselected access cannot start a handshake.
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = 0x20000004
    dut.wb_data_i.value = 0x12345678
    dut.wb_we_i.value = 1
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for _ in range(8):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.wb_ack_o.value) == 0
        assert int(dut.wb_err_o.value) == 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await cycles(dut, 3)
    assert await wb_read(dut, 4) == 0x93a65c27

    # Reset is active low and clears the readable configuration registers.
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await Timer(1, unit="ns")
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await cycles(dut, 5)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    await cycles(dut, 5)
    for address in (4, 8, 12, 16, 20, 24):
        assert await wb_read(dut, address) == 0


@cocotb.test()
async def cold_reset_and_resume(dut):
    link = await start(dut)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    for _ in range(200):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.ac97_reset_pad_o_.value) == 0
    await RisingEdge(dut.clk_i)
    await Timer(1, unit="ns")
    assert int(dut.ac97_reset_pad_o_.value) == 1

    await wb_write(dut, 0, 1)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await cycles(dut, 180)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await cycles(dut, 30)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # Stop the bit clock in the low-SYNC portion of a frame.
    for _ in range(1000):
        if 30 <= link.c <= 100:
            break
        await Timer(50, unit="ns")
    else:
        assert False, "frame counter did not reach the stopping window"
    link.running = False
    await cycles(dut, 50)
    assert int(dut.suspended_o.value) == 1
    assert int(dut.sync_pad_o.value) == 0
    assert await wb_read(dut, 0) == 2

    await wb_write(dut, 0, 2)
    await cycles(dut, 4)
    assert int(dut.sync_pad_o.value) == 1
    await cycles(dut, 150)
    assert int(dut.sync_pad_o.value) == 1
    await cycles(dut, 150)
    assert int(dut.sync_pad_o.value) == 0

    link.running = True
    await cycles(dut, 30)
    assert int(dut.suspended_o.value) == 0
    assert await wb_read(dut, 0) == 0


@cocotb.test()
async def dma_and_interrupts(dut):
    await start(dut)
    # Empty output FIFOs satisfy all four threshold selections.
    await wb_write(dut, 4, 0x71615141)
    await wb_write(dut, 8, 0x00007141)
    await cycles(dut, 15)
    assert int(dut.dma_req_o.value) == 0x03f

    level_mask = sum(1 << (2 + 3 * k) for k in range(6))
    await wb_write(dut, 20, level_mask)
    await cycles(dut, 5)
    assert int(dut.int_o.value) == 1

    dut.dma_ack_i.value = 0x15
    await cycles(dut, 4)
    assert int(dut.dma_req_o.value) == 0x2a
    dut.dma_ack_i.value = 0
    await cycles(dut, 5)
    assert int(dut.dma_req_o.value) == 0x3f

    status = await wb_read(dut, 24)
    assert status == level_mask
    # The level sources reassert after the read-to-clear operation.
    await cycles(dut, 5)
    assert await wb_read(dut, 24) == level_mask

    await wb_write(dut, 4, 0)
    await wb_write(dut, 8, 0)
    await cycles(dut, 10)
    # Requests are latched until acknowledged, even after EN goes low.
    assert int(dut.dma_req_o.value) == 0x3f
    dut.dma_ack_i.value = 0x1ff
    await cycles(dut, 4)
    assert int(dut.dma_req_o.value) == 0
    dut.dma_ack_i.value = 0
    await wb_read(dut, 24)
    await cycles(dut, 4)
    assert await wb_read(dut, 24) == 0
    await cycles(dut, 4)
    assert int(dut.int_o.value) == 0


@cocotb.test()
async def codec_register_serial_access(dut):
    link = await start(dut, slot0=0x8000, slot2=0xabcd0)
    await wb_write(dut, 16, (0x35 << 16) | 0x5a7c)
    await wait_frames(link, 5)

    frames = link.frames
    saw_write_tag = False
    for frame in frames:
        if "x" in frame or "z" in frame:
            continue
        tag = field(frame, 0, 16)
        if (tag & 0xe000) == 0xe000:
            saw_write_tag = True
    assert saw_write_tag
    last = frames[-1]
    assert field(last, 0, 16) == 0
    assert field(last, 16, 20) == (0x35 << 12)
    assert field(last, 36, 20) == 0x5a7c0
    assert field(last, 56, 200) == 0
    assert await wb_read(dut, 16) == 0x00350000
    assert (await wb_read(dut, 24)) & 3 == 2

    await wb_write(dut, 16, 0x80000000 | (0x52 << 16) | 0x1234)
    first = len(link.frames)
    await wait_frames(link, 6)
    saw_read_tag = False
    for frame in link.frames[first:]:
        if "x" in frame or "z" in frame:
            continue
        tag = field(frame, 0, 16)
        if (tag & 0xe000) == 0xc000:
            saw_read_tag = True
    assert saw_read_tag
    assert await wb_read(dut, 16) == 0x8052abcd
    assert (await wb_read(dut, 24)) & 3 == 1
    last = link.frames[-1]
    assert field(last, 16, 20) == (0x80000 | (0x52 << 12))
    assert field(last, 36, 20) == 0x12340


@cocotb.test()
async def output_fifo_serial_samples(dut):
    link = await start(dut, slot0=0x8000)
    # Initialize the otherwise unreset slot-2 data register.
    await wb_write(dut, 16, 0)
    await wb_write(dut, 4, 0x09)  # o3 enabled, 20-bit samples
    samples = (0x12345, 0xabcde, 0x00001, 0xfedcb)
    for sample in samples:
        await wb_write(dut, 0x20, sample)
    await wait_frames(link, 7)

    observed = []
    for frame in link.frames:
        if "x" in frame or "z" in frame:
            continue
        tag = field(frame, 0, 16)
        if tag & 0x1000:
            assert tag & 0x8000
            observed.append(field(frame, 56, 20))
    assert observed == list(samples)


@cocotb.test()
async def input_fifo_serial_samples(dut):
    sample = 0xabcde
    link = await start(
        dut, slot0=0x9a00,
        slot3=sample, slot4=sample, slot6=sample
    )
    cocotb.start_soon(probe_in(dut))
    # i3: 16-bit packed; i4: 18-bit; i6: 20-bit.
    await wb_write(dut, 12, 0x00090501)
    await wait_frames(link, 3)
    dut._log.info(f"MEM i3 w0={sv(dut.u9.mem[0])} w1={sv(dut.u9.mem[1])} i4 w0={sv(dut.u10.mem[0])} w1={sv(dut.u10.mem[1])} i6 w0={sv(dut.u11.mem[0])} w1={sv(dut.u11.mem[1])}")
    assert await wb_read(dut, 0x38) == 0xabcdabcd
    assert await wb_read(dut, 0x3c) == (sample >> 2)
    assert await wb_read(dut, 0x40) == sample
