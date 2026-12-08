import cocotb
from cocotb.triggers import Timer


async def tick(dut, count=1):
    for unused in range(count):
        dut.clk_i.value = 0
        await Timer(5, unit="ns")
        dut.clk_i.value = 1
        await Timer(5, unit="ns")


async def start(dut):
    dut.clk_i.value = 0
    dut.bit_clk_pad_i.value = 0
    dut.sdata_pad_i.value = 0
    dut.wb_data_i.value = 0
    dut.wb_addr_i.value = 0
    dut.wb_sel_i.value = 15
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.dma_ack_i.value = 0
    dut.rst_i.value = 0
    await tick(dut, 5)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    dut.rst_i.value = 1
    await tick(dut, 5)


async def access(dut, addr, value=None, select=15):
    dut.wb_addr_i.value = addr
    dut.wb_sel_i.value = select
    dut.wb_we_i.value = int(value is not None)
    if value is not None:
        dut.wb_data_i.value = value
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for unused in range(12):
        await tick(dut)
        assert int(dut.wb_err_o.value) == 0
        if int(dut.wb_ack_o.value):
            result = int(dut.wb_data_o.value)
            await tick(dut)
            dut.wb_cyc_i.value = 0
            dut.wb_stb_i.value = 0
            dut.wb_we_i.value = 0
            await tick(dut, 4)
            return result
    assert False, "Wishbone access timeout"


@cocotb.test()
async def control_registers_and_suspend(dut):
    await start(dut)
    for address in (4, 8, 12, 20):
        assert await access(dut, address) == 0
    # Channel configuration uses independent bytes, including bit 7.
    for address, value, expected in ((4, 0x80a0c0e0, 0x80a0c0e0),
                                     (8, 0x1234a080, 0xa080),
                                     (12, 0x9280a0c0, 0x80a0c0),
                                     (20, 0xe5a12345, 0x05a12345)):
        await access(dut, address, value, 0)
        assert await access(dut, address) == expected
        assert await access(dut, address + 0x80) == expected
    await tick(dut, 250)
    assert int(dut.ac97_reset_pad_o_.value) == 1
    assert int(dut.suspended_o.value) == 1
    assert (await access(dut, 0)) & 2
    # Two-stage sampling and suspend detection eventually observe bit-clock activity.
    for unused in range(8):
        dut.bit_clk_pad_i.value = 1
        await tick(dut, 4)
        dut.bit_clk_pad_i.value = 0
        await tick(dut, 4)
    assert int(dut.suspended_o.value) == 0
    await tick(dut, 40)
    assert int(dut.suspended_o.value) == 1
    await access(dut, 0, 1)
    await tick(dut, 3)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await tick(dut, 210)
    assert int(dut.ac97_reset_pad_o_.value) == 1


async def codec_link(dut, frames, slots=None):
    """Supply codec frames and sample output, with noncoincident clock edges."""
    if slots is None:
        slots = [0x9a00, 0, 0x24680, 0xabcde, 0x12345, 0, 0xfedcb] + [0] * 6
    incoming = []
    for index, value in enumerate(slots):
        width = 16 if index == 0 else 20
        incoming.extend((value >> shift) & 1 for shift in range(width - 1, -1, -1))
    phase = -1
    previous_sync = 0
    frame_number = 0
    capture = []
    await Timer(2, unit="ns")
    while True:
        dut.bit_clk_pad_i.value = 1
        await Timer(1, unit="ns")
        sync = int(dut.sync_pad_o.value)
        if phase >= 0:
            phase = (phase + 1) & 255
            index = (phase - 2) & 255
            if index == 0:
                capture = []
                # Changes to the codec's input slots take effect at a frame boundary.
                incoming = []
                for slot, value in enumerate(slots):
                    width = 16 if slot == 0 else 20
                    incoming.extend((value >> shift) & 1 for shift in range(width - 1, -1, -1))
            # Initial transmit latches are intentionally not reset.
            if frame_number >= 2:
                capture.append(int(dut.sdata_pad_o.value))
                if len(capture) == 256:
                    frames.append(capture)
        if sync and not previous_sync:
            phase = 1
            frame_number += 1
        previous_sync = sync
        if phase >= 0:
            dut.sdata_pad_i.value = incoming[(phase - 2) & 255]
        await Timer(19, unit="ns")
        dut.bit_clk_pad_i.value = 0
        await Timer(20, unit="ns")


def frame_slot(bits, slot):
    start = 0 if slot == 0 else 16 + 20 * (slot - 1)
    width = 16 if slot == 0 else 20
    value = 0
    for bit in bits[start:start + width]:
        value = (value << 1) | bit
    return value


@cocotb.test()
async def audio_frames_and_fifos(dut):
    await start(dut)
    # Enable 20-bit output and input channels before starting the codec clock.
    await access(dut, 4, 0x00000909)
    await access(dut, 12, 0x00090909)
    await access(dut, 0x20, 0x00054321)
    await access(dut, 0x24, 0x000a5b6c)
    # Slot 2's backing register has no reset; initialize it explicitly.
    await access(dut, 0x10, 0x00345678)
    frames = []
    link = cocotb.start_soon(codec_link(dut, frames))
    await tick(dut, 6200)
    link.cancel()
    assert len(frames) >= 3
    assert any((frame_slot(frame, 0) & 0x1000) and
               frame_slot(frame, 3) == 0x54321 for frame in frames)
    assert any((frame_slot(frame, 0) & 0x0800) and
               frame_slot(frame, 4) == 0xa5b6c for frame in frames)
    assert await access(dut, 0x38) == 0xabcde
    assert await access(dut, 0x3c) == 0x12345
    assert await access(dut, 0x40) == 0xfedcb


@cocotb.test()
async def packed_16bit_and_18bit_fifo_samples(dut):
    await start(dut)
    # o3/i3: 16-bit; o4/i4: 18-bit.
    await access(dut, 4, 0x0501)
    await access(dut, 12, 0x0501)
    await access(dut, 0x20, 0x56781234)
    await access(dut, 0x24, 0x23456)
    await access(dut, 0x10, 0)
    frames = []
    link = cocotb.start_soon(codec_link(dut, frames))
    await tick(dut, 6200)
    link.cancel()
    samples = [frame_slot(frame, 3) for frame in frames if frame_slot(frame, 0) & 0x1000]
    assert 0x12340 in samples and 0x56780 in samples
    assert samples.index(0x12340) < samples.index(0x56780)
    assert any((frame_slot(frame, 0) & 0x0800) and
               frame_slot(frame, 4) == 0x8d158 for frame in frames)
    assert await access(dut, 0x38) == 0xabcdabcd
    assert await access(dut, 0x3c) == (0x12345 >> 2)


@cocotb.test()
async def fifo_interrupt_and_dma_latching(dut):
    await start(dut)
    await access(dut, 20, (1 << 2) | (1 << 4))
    # o3: enabled, 20-bit, DMA enabled, empty-only threshold.
    await access(dut, 4, 0x79)
    await tick(dut, 12)
    assert int(dut.dma_req_o.value) & 1
    assert int(dut.int_o.value) == 1
    assert (await access(dut, 24)) & (1 << 2)
    dut.dma_ack_i.value = 1
    await tick(dut, 4)
    assert not (int(dut.dma_req_o.value) & 1)
    dut.dma_ack_i.value = 0
    await tick(dut, 4)
    assert int(dut.dma_req_o.value) & 1
    # Five writes with no codec clock overrun the four-word FIFO.
    for value in (1, 2, 3, 4, 5):
        await access(dut, 0x20, value)
    await tick(dut, 6)
    assert (await access(dut, 24)) & (1 << 4)
    await tick(dut, 4)
    assert (await access(dut, 24)) & (1 << 4)


@cocotb.test()
async def codec_register_frames_and_completion(dut):
    await start(dut)
    # Seed the unreset transmit-data register before observing the link.
    await access(dut, 0x10, 0)
    frames = []
    link = cocotb.start_soon(codec_link(dut, frames))
    await tick(dut, 2300)
    await access(dut, 0x10, 0x00345678)
    await tick(dut, 2400)
    assert any((frame_slot(frame, 0) & 0x6000) == 0x6000 and
               frame_slot(frame, 1) == 0x34000 and
               frame_slot(frame, 2) == 0x56780 for frame in frames)
    assert (await access(dut, 0x18)) & 2
    frames.clear()
    await access(dut, 0x10, 0x801b0000)
    await tick(dut, 4300)
    assert any((frame_slot(frame, 0) & 0x6000) == 0x4000 and
               frame_slot(frame, 1) == 0x9b000 for frame in frames)
    assert await access(dut, 0x10) == 0x801b2468
    assert (await access(dut, 0x18)) & 1
    link.cancel()


@cocotb.test()
async def output_thresholds_and_dma(dut):
    await start(dut)
    # 20-bit mode: status is (word count - 1) modulo four while no samples are consumed.
    await access(dut, 4, 0x49)
    for words in range(5):
        if words:
            await access(dut, 0x20, words)
        for threshold in range(4):
            await access(dut, 4, 0x49 | (threshold << 4))
            dut.dma_ack_i.value = 1
            await tick(dut, 5)
            dut.dma_ack_i.value = 0
            await tick(dut, 5)
            expected = words == 0 or (threshold == 0 and words < 4) or (
                threshold == 1 and 0 < words < 3) or (threshold == 2 and words == 1)
            assert bool(int(dut.dma_req_o.value) & 1) == expected, (
                f"words={words}, threshold={threshold}")


@cocotb.test()
async def slot_request_gating_all_channels(dut):
    await start(dut)
    await access(dut, 4, 0x0b0b0b0b)
    await access(dut, 8, 0x0b0b)
    # i3 uses SRS and a full-only DMA threshold.
    await access(dut, 12, 0x7b)
    values = (0x12345, 0x23456, 0x34567, 0x45678, 0x56789, 0x6789a)
    for index, value in enumerate(values):
        await access(dut, 0x20 + 4 * index, value)
    await access(dut, 0x10, 0)
    slots = [0x8000, 0xfffff, 0, 0xabcde, 0, 0, 0] + [0] * 6
    frames = []
    link = cocotb.start_soon(codec_link(dut, frames, slots))
    await tick(dut, 6200)
    assert len(frames) >= 3
    assert all(not (frame_slot(frame, 0) & 0x1bc0) for frame in frames)
    assert not (int(dut.dma_req_o.value) & (1 << 6))
    frames.clear()
    slots[0] = 0x9000
    slots[1] = 0
    await tick(dut, 8200)
    for slot, tag, value in zip((3, 4, 6, 7, 8, 9),
                                (0x1000, 0x0800, 0x0200, 0x0100, 0x0080, 0x0040), values):
        assert any((frame_slot(frame, 0) & tag) and frame_slot(frame, slot) == value
                   for frame in frames), f"missing sample for slot {slot}"
    assert int(dut.dma_req_o.value) & (1 << 6)
    link.cancel()


@cocotb.test()
async def suspend_resume_request(dut):
    await start(dut)
    # Advance the bit counter beyond its SYNC window before stopping the clock.
    for unused in range(25):
        dut.bit_clk_pad_i.value = 1
        await tick(dut, 4)
        dut.bit_clk_pad_i.value = 0
        await tick(dut, 4)
    await tick(dut, 45)
    assert int(dut.suspended_o.value) == 1
    assert int(dut.sync_pad_o.value) == 0
    await access(dut, 0, 2)
    assert int(dut.sync_pad_o.value) == 1
    await tick(dut, 310)
    assert int(dut.sync_pad_o.value) == 0
