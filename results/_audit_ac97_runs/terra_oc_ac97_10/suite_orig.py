import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from random import Random


async def bit_clock(dut):
    # Offset the bit clock so its edges never coincide with system-clock rises.
    await Timer(3, unit="ns")
    await Clock(dut.bit_clk_pad_i, 80, unit="ns").start()


async def start(dut):
    dut.clk_i.value = 0
    dut.bit_clk_pad_i.value = 0
    dut.sdata_pad_i.value = 0
    dut.rst_i.value = 0
    dut.wb_data_i.value = 0
    dut.wb_addr_i.value = 0
    dut.wb_sel_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.dma_ack_i.value = 0

    cocotb.start_soon(Clock(dut.clk_i, 10, unit="ns").start())
    bit_task = cocotb.start_soon(bit_clock(dut))
    await ClockCycles(dut.clk_i, 5)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    return bit_task


async def sys_cycles(dut, count):
    for unused in range(count):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")


async def wb_access(dut, addr, write=False, data=0, sel=15):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = addr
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
    result = int(dut.wb_data_o.value) if not write else 0

    # The side effect occurs at the edge ending the ACK cycle.
    await RisingEdge(dut.clk_i)
    await Timer(1, unit="ns")
    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await sys_cycles(dut, 2)
    return result


async def wb_write(dut, addr, data, sel=15):
    await wb_access(dut, addr, True, data, sel)


async def wb_read(dut, addr):
    return await wb_access(dut, addr)


@cocotb.test()
async def register_access_and_aliases(dut):
    await start(dut)
    await sys_cycles(dut, 10)

    for addr in (4, 8, 12, 16, 20, 24):
        assert await wb_read(dut, addr) == 0

    rng = Random(7812)
    masks = {1: 0xffffffff, 2: 0xffff, 3: 0xffffff, 5: 0x1fffffff}
    expected = {1: 0, 2: 0, 3: 0, 5: 0}

    for unused in range(70):
        word = rng.choice((1, 2, 3, 5))
        value = rng.getrandbits(32)
        alias = rng.randrange(0, 1 << 18) << 7
        addr = alias | (word << 2) | rng.randrange(4)
        await wb_write(dut, addr, value, rng.randrange(16))
        expected[word] = value & masks[word]
        for check in (word, rng.choice((1, 2, 3, 5))):
            read_alias = (rng.randrange(0, 1 << 18) << 7) | (check << 2)
            assert await wb_read(dut, read_alias) == expected[check]

    # CRAC's written data is not part of its readback.
    for value in (0x0075abcd, 0x00421234, 0x0000ffff):
        await wb_write(dut, 16, value, 0)
        assert await wb_read(dut, 16) == (value & 0x007f0000)

    # The register read mux uses bits [4:2], even for otherwise unused words.
    await wb_write(dut, 4, 0xa5963cc3)
    assert await wb_read(dut, 0x44) == 0xa5963cc3
    assert await wb_read(dut, 0x64) == 0xa5963cc3

    # Selection 7 retains the last selected register value.
    assert await wb_read(dut, 4) == 0xa5963cc3
    assert await wb_read(dut, 0x1c) == 0xa5963cc3

    csr = await wb_read(dut, 0)
    assert csr == 2 * int(dut.suspended_o.value)


@cocotb.test()
async def handshake_equations(dut):
    await start(dut)
    await sys_cycles(dut, 8)
    rd1 = 0
    rd2 = 0
    wr1 = 0
    wr2 = 0
    ack = 0
    rng = Random(441)

    for n in range(900):
        await FallingEdge(dut.clk_i)
        if n < 20:
            cyc, stb, we, selected = 1, 1, 1, 1
        else:
            cyc = rng.randrange(2)
            stb = rng.randrange(2)
            we = rng.randrange(2)
            selected = rng.randrange(2)
        addr = (0 if selected else 0x20000000) | (rng.randrange(32) << 2)
        dut.wb_addr_i.value = addr
        dut.wb_data_i.value = rng.getrandbits(32)
        dut.wb_sel_i.value = rng.randrange(16)
        dut.wb_cyc_i.value = cyc
        dut.wb_stb_i.value = stb
        dut.wb_we_i.value = we

        rd = rd1 and not rd2 and cyc and stb and not we
        wr = wr1 and not wr2 and cyc and stb and we
        next_ack = int((rd or wr) and cyc and stb and not ack)
        next_rd1 = int(not rd2 and cyc and stb and not we and selected)
        next_rd2 = int(rd and cyc and stb and not we)
        next_wr1 = int(not wr and cyc and stb and we and selected)
        next_wr2 = int(wr1 and cyc and stb and we)

        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.wb_ack_o.value) == next_ack, "ACK mismatch at cycle %d" % n
        assert int(dut.wb_err_o.value) == 0
        rd1, rd2, wr1, wr2, ack = next_rd1, next_rd2, next_wr1, next_wr2, next_ack


@cocotb.test()
async def cold_reset_and_suspend(dut):
    bit_task = await start(dut)

    # The prescaler ticks on cycles 50, 100, 150 and 200. The pad
    # sees the resulting counter value on the following edge.
    for cycle in range(1, 202):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.ac97_reset_pad_o_.value) == int(cycle >= 201)

    await wb_write(dut, 0, 1)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await sys_cycles(dut, 210)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # Stop with the normal SYNC waveform low, so the resume pulse is
    # observable without depending on the unreset sync_beat register.
    for unused in range(300):
        await RisingEdge(dut.bit_clk_pad_i)
        await Timer(1, unit="ns")
        if int(dut.sync_pad_o.value) == 0:
            break
    else:
        assert False, "normal SYNC did not go low"
    bit_task.cancel()
    await sys_cycles(dut, 50)
    assert int(dut.suspended_o.value) == 1
    assert await wb_read(dut, 0) == 2

    await wb_write(dut, 0, 2)
    assert int(dut.sync_pad_o.value) == 1
    high_cycles = 0
    for unused in range(320):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        if int(dut.sync_pad_o.value) == 0:
            break
        high_cycles += 1
    else:
        assert False, "resume SYNC did not end"
    assert 190 <= high_cycles <= 255


@cocotb.test()
async def dma_interrupts_and_fifo_full(dut):
    await start(dut)
    await sys_cycles(dut, 20)

    # All six output channels: enabled, DMA enabled, threshold 3.
    await wb_write(dut, 4, 0x71717171)
    await wb_write(dut, 8, 0x7171)
    # Empty input FIFOs at threshold 3 must not request DMA.
    await wb_write(dut, 12, 0x717171)
    await sys_cycles(dut, 12)
    assert int(dut.dma_req_o.value) == 0x03f

    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0x015
    await sys_cycles(dut, 5)
    assert int(dut.dma_req_o.value) == 0x02a
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    await sys_cycles(dut, 6)
    assert int(dut.dma_req_o.value) == 0x03f

    level_mask = sum(1 << (2 + 3 * k) for k in range(6))
    await wb_write(dut, 20, level_mask)
    await sys_cycles(dut, 5)
    assert int(dut.int_o.value) == 1
    status = await wb_read(dut, 24)
    assert status & level_mask == level_mask

    # Disable all channels, then clear and check that no level source
    # remains to repopulate INTS.
    await wb_write(dut, 4, 0)
    await wb_write(dut, 8, 0)
    await wb_write(dut, 12, 0)
    await sys_cycles(dut, 8)
    await wb_read(dut, 24)
    await sys_cycles(dut, 5)
    assert await wb_read(dut, 24) == 0
    await sys_cycles(dut, 3)
    assert int(dut.int_o.value) == 0

    # Requests hold after their level condition disappears until ACK.
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0x1ff
    await sys_cycles(dut, 4)
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    await wb_write(dut, 4, 0x71)
    await sys_cycles(dut, 6)
    assert int(dut.dma_req_o.value) & 1

    for value in (0x11112222, 0x33334444, 0x55556666, 0x77778888):
        await wb_write(dut, 0x20, value)
    await sys_cycles(dut, 5)
    assert int(dut.dma_req_o.value) & 1
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 1
    await sys_cycles(dut, 4)
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    await sys_cycles(dut, 5)
    assert (int(dut.dma_req_o.value) & 1) == 0

    # A fifth push is not blocked and records an overrun.
    await wb_write(dut, 0x20, 0xabcdef01)
    await sys_cycles(dut, 5)
    status = await wb_read(dut, 24)
    assert status & (1 << 4)


async def capture_frame(dut):
    await RisingEdge(dut.sync_pad_o)
    bits = []
    syncs = []
    for unused in range(256):
        await RisingEdge(dut.bit_clk_pad_i)
        await Timer(1, unit="ns")
        bits.append(int(dut.sdata_pad_o.value))
        syncs.append(int(dut.sync_pad_o.value))
    return bits, syncs


def bits_value(bits):
    value = 0
    for bit in bits:
        value = (value << 1) | bit
    return value


@cocotb.test()
async def transmit_frames_and_codec_commands(dut):
    await start(dut)
    await wb_write(dut, 16, 0x0055abcd)
    await ClockCycles(dut.bit_clk_pad_i, 256 * 4)

    bits, syncs = await capture_frame(dut)
    assert syncs == [1] * 15 + [0] * 240 + [1]
    assert bits_value(bits[0:16]) == 0
    assert bits_value(bits[16:36]) == (0x55 << 12)
    assert bits_value(bits[36:56]) == (0xabcd << 4)
    assert bits_value(bits[56:]) == 0

    status = await wb_read(dut, 24)
    assert status & 2

    # A read command eventually completes with zero input slot 2.
    await wb_write(dut, 16, 0x8032f00d)
    await ClockCycles(dut.bit_clk_pad_i, 256 * 5)
    bits, syncs = await capture_frame(dut)
    assert syncs == [1] * 15 + [0] * 240 + [1]
    assert bits_value(bits[0:16]) == 0
    assert bits_value(bits[16:36]) == ((1 << 19) | (0x32 << 12))
    assert bits_value(bits[36:56]) == (0xf00d << 4)
    assert bits_value(bits[56:]) == 0
    assert await wb_read(dut, 16) == 0x80320000
    status = await wb_read(dut, 24)
    assert status & 1


def append_bits(target, value, width):
    for shift in range(width - 1, -1, -1):
        target.append((value >> shift) & 1)


async def codec_input(dut, samples):
    frame = []
    # Codec ready and valid tags for input slots 3, 4 and 6.
    append_bits(frame, 0x9a00, 16)
    for slot in range(1, 13):
        append_bits(frame, samples.get(slot, 0), 20)

    await RisingEdge(dut.sync_pad_o)
    while True:
        for bit in frame:
            await RisingEdge(dut.bit_clk_pad_i)
            await Timer(1, unit="ns")
            dut.sdata_pad_i.value = bit


@cocotb.test()
async def receive_fifo_sample_modes(dut):
    await start(dut)
    samples = {3: 0xabcde, 4: 0x13579, 6: 0xe2468}
    cocotb.start_soon(codec_input(dut, samples))
    await ClockCycles(dut.bit_clk_pad_i, 256 * 3)

    for config, mode in ((9, 20), (5, 18), (1, 16)):
        # Disabling resets the FIFO pointers before each mode.
        await wb_write(dut, 12, 0)
        await sys_cycles(dut, 8)
        await wb_write(dut, 12, config * 0x010101)
        await ClockCycles(dut.bit_clk_pad_i, 256 * 12)

        for addr, slot in ((0x38, 3), (0x3c, 4), (0x40, 6)):
            sample = samples[slot]
            if mode == 20:
                expected = sample
            elif mode == 18:
                expected = sample >> 2
            else:
                half = sample >> 4
                expected = (half << 16) | half
            for unused in range(4):
                assert await wb_read(dut, addr) == expected
