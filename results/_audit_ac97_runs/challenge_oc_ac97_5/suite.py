import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.counter = 255
        self.frame_bits = []

    async def step(self, count=1):
        for unused in range(count):
            self.dut.clk_i.value = 0
            await Timer(5, unit="ns")
            self.dut.clk_i.value = 1
            await Timer(5, unit="ns")

    async def reset(self):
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
        await self.step(6)
        d.rst_i.value = 1
        self.counter = 255
        self.frame_bits = []

    async def write(self, addr, data, sel=15):
        d = self.dut
        d.wb_addr_i.value = addr
        d.wb_data_i.value = data
        d.wb_sel_i.value = sel
        d.wb_we_i.value = 1
        d.wb_cyc_i.value = 1
        d.wb_stb_i.value = 1
        seen = False
        for unused in range(8):
            await self.step()
            assert int(d.wb_err_o.value) == 0
            if int(d.wb_ack_o.value):
                seen = True
                break
        assert seen, "Wishbone write timed out"
        # The write takes effect at the edge ending the ACK cycle.
        await self.step()
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        d.wb_we_i.value = 0
        await self.step(2)

    async def read(self, addr, sel=15):
        d = self.dut
        d.wb_addr_i.value = addr
        d.wb_sel_i.value = sel
        d.wb_we_i.value = 0
        d.wb_cyc_i.value = 1
        d.wb_stb_i.value = 1
        seen = False
        value = 0
        for unused in range(8):
            await self.step()
            assert int(d.wb_err_o.value) == 0
            if int(d.wb_ack_o.value):
                value = int(d.wb_data_o.value)
                seen = True
                break
        assert seen, "Wishbone read timed out"
        # FIFO pops happen at the edge ending the ACK cycle.
        await self.step()
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        await self.step(2)
        return value

    async def frames(self, number, incoming):
        """Run bit clocks and return complete observed output frames."""
        d = self.dut
        complete = []
        for unused in range(number * 256):
            old_counter = self.counter
            suspended = int(d.suspended_o.value)
            d.bit_clk_pad_i.value = 1
            await self.step()
            if suspended:
                self.counter = 255
            else:
                self.counter = (old_counter + 1) & 255

            assert int(d.sync_pad_o.value) == int(old_counter <= 15), (
                "SYNC timing at counter %d" % old_counter
            )

            j = (self.counter - 2) & 255
            if j == 0:
                self.frame_bits = []
            if len(self.frame_bits) == j:
                self.frame_bits.append(int(d.sdata_pad_o.value))
                if j == 255:
                    complete.append(self.frame_bits)
                    self.frame_bits = []

            await self.step(2)
            d.sdata_pad_i.value = incoming[j]
            d.bit_clk_pad_i.value = 0
            await self.step(3)
        return complete


def make_frame(tag, slots):
    bits = []
    for shift in range(15, -1, -1):
        bits.append((tag >> shift) & 1)
    for slot in range(1, 13):
        value = slots[slot - 1]
        for shift in range(19, -1, -1):
            bits.append((value >> shift) & 1)
    return bits


def field(bits, start, width):
    value = 0
    for bit in bits[start:start + width]:
        value = (value << 1) | bit
    return value


@cocotb.test()
async def registers_and_wishbone(dut):
    b = Bench(dut)
    await b.reset()
    await b.step(10)

    for addr in (4, 8, 12, 16, 20, 24):
        assert await b.read(addr) == 0

    rng = Random(137)
    for unused in range(24):
        values = []
        for channel in range(9):
            byte = rng.randrange(256) & 254
            if (byte & 12) == 12:
                byte &= 251
            values.append(byte)
        occ0 = sum(values[i] << (8 * i) for i in range(4))
        occ1 = values[4] | (values[5] << 8)
        icc = values[6] | (values[7] << 8) | (values[8] << 16)
        mask = rng.randrange(1 << 32)
        sel = rng.randrange(16)

        await b.write(4, occ0, sel)
        await b.write(8, occ1 | 0xA5A50000, sel)
        await b.write(12, icc | 0xA5000000, sel)
        await b.write(20, mask, sel)
        assert await b.read(4) == occ0
        assert await b.read(8) == occ1
        assert await b.read(12) == icc
        assert await b.read(20) == (mask & 0x1FFFFFFF)

        # Upper address bits below bit 29 and the byte offset are ignored.
        assert await b.read(0x180 + 5) == occ0
        assert await b.read(0x280 + 10) == occ1
        assert await b.read(0x380 + 15) == icc

        # Non-FIFO words use only address bits [4:2] for register reads.
        assert await b.read(0x24) == occ0
        assert await b.read(0x28) == occ1
        assert await b.read(0x2C) == icc

    # Word 7 holds the most recently selected register read value.
    await b.write(4, 0x12345290)
    assert await b.read(4) == 0x12345290
    assert await b.read(0x1C) == 0x12345290
    assert await b.read(0x5C) == 0x12345290

    # Unselected accesses cannot start a new transaction.
    dut.wb_addr_i.value = 0x20000004
    dut.wb_data_i.value = 0xDEADBEEF
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    dut.wb_we_i.value = 1
    for unused in range(7):
        await b.step()
        assert int(dut.wb_ack_o.value) == 0
        assert int(dut.wb_err_o.value) == 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await b.step(3)
    assert await b.read(4) == 0x12345290

    # Configuration registers have asynchronous active-low reset.
    dut.rst_i.value = 0
    await Timer(1, unit="ns")
    await b.step(4)
    dut.rst_i.value = 1
    await b.step(4)
    for addr in (4, 8, 12, 16, 20, 24):
        assert await b.read(addr) == 0


@cocotb.test()
async def reset_suspend_and_resume(dut):
    b = Bench(dut)
    await b.reset()

    # Four prescaler ticks are followed by the reset output's release edge.
    for unused in range(200):
        await b.step()
        assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.step()
    assert int(dut.ac97_reset_pad_o_.value) == 1
    assert int(dut.suspended_o.value) == 1
    assert (await b.read(0)) == 2

    # Establish a known sync_beat while the counter is held at 255.
    dut.bit_clk_pad_i.value = 1
    await b.step(3)
    dut.bit_clk_pad_i.value = 0
    await b.step(45)
    assert int(dut.suspended_o.value) == 1
    assert int(dut.sync_pad_o.value) == 0

    await b.write(0, 2)
    await b.step(3)
    assert int(dut.sync_pad_o.value) == 1
    await b.step(310)
    assert int(dut.sync_pad_o.value) == 0

    # Restarting the bit clock clears the suspend indication.
    dut.bit_clk_pad_i.value = 1
    await b.step(8)
    assert int(dut.suspended_o.value) == 0
    dut.bit_clk_pad_i.value = 0
    await b.step(45)
    assert int(dut.suspended_o.value) == 1

    # A CSR cold reset request reasserts the pad and holds it low.
    await b.write(0, 1)
    await b.step(3)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.step(180)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.step(30)
    assert int(dut.ac97_reset_pad_o_.value) == 1


@cocotb.test()
async def output_dma_thresholds_and_interrupts(dut):
    b = Bench(dut)
    await b.reset()
    await b.step(12)

    # With the link stopped, output FIFO occupancy changes only on pushes.
    # Re-arm the sticky DMA request after every occupancy change.
    for channel in range(6):
        reg = 4 if channel < 4 else 8
        shift = 8 * (channel if channel < 4 else channel - 4)
        for threshold in range(4):
            await b.write(4, 0)
            await b.write(8, 0)
            await b.step(5)
            config = 1 | 0x40 | (threshold << 4)
            await b.write(reg, config << shift)
            for occupancy in range(5):
                if occupancy:
                    await b.write(0x20 + 4 * channel, 0x10203040 + occupancy)
                dut.dma_ack_i.value = 0x1FF
                await b.step(4)
                assert int(dut.dma_req_o.value) == 0
                dut.dma_ack_i.value = 0
                await b.step(6)
                if occupancy == 0:
                    expected = True
                elif threshold == 0:
                    expected = occupancy < 4
                elif threshold == 1:
                    expected = occupancy < 3
                elif threshold == 2:
                    expected = occupancy == 1
                else:
                    expected = False
                got = int(dut.dma_req_o.value)
                assert got == ((1 << channel) if expected else 0), (
                    "DMA channel %d threshold %d occupancy %d got %x"
                    % (channel, threshold, occupancy, got)
                )

    # Reset clears sticky source flags and interrupt status.
    dut.rst_i.value = 0
    await b.step(5)
    dut.rst_i.value = 1
    dut.dma_ack_i.value = 0
    await b.step(8)
    await b.write(4, 1)
    for value in range(5):
        await b.write(0x20, 0x80000000 | value)
    await b.write(20, 1 << 4)
    await b.step(5)
    assert int(dut.int_o.value) == 1
    status = await b.read(24)
    assert status & (1 << 4)
    # The FIFO overrun source itself is sticky, so it reasserts INTS.
    await b.step(5)
    assert (await b.read(24)) & (1 << 4)
    await b.write(20, 0)
    await b.step(4)
    assert int(dut.int_o.value) == 0


@cocotb.test()
async def serial_frames_codec_access_and_input_fifos(dut):
    b = Bench(dut)
    await b.reset()

    # A constant codec frame: ready, all three input slot tags valid,
    # all output slots requested, and distinct sample values.
    slots = [0] * 12
    slots[0] = 0
    slots[1] = 0x24680
    slots[2] = 0xABCDE
    slots[3] = 0x54321
    slots[5] = 0x13579
    incoming = make_frame(0x9A00, slots)

    # Prime timing and receive latches before issuing the codec command.
    await b.frames(2, incoming)
    await b.write(16, 0x8055ABCD)
    observed = await b.frames(6, incoming)
    assert len(observed) >= 4

    frame = observed[-1]
    tag = field(frame, 0, 16)
    assert (tag & 0x1FFF) == 0
    assert ((tag >> 15) & 1) == int((tag & 0x7FC0) != 0)
    assert field(frame, 16, 20) == (0x80000 | (0x55 << 12))
    assert field(frame, 36, 20) == 0xABCD0
    for slot in range(3, 13):
        assert field(frame, 16 + 20 * (slot - 1), 20) == 0

    crac = await b.read(16)
    assert crac == 0x80552468
    assert (await b.read(24)) & 1

    # Input channel modes: packed 16-bit, 18-bit, and 20-bit.
    # All use the per-slot valid tags in the incoming frame.
    await b.write(12, 0x0B0703)
    await b.frames(7, incoming)
    expected = (0xABCDABCD, 0x54321 >> 2, 0x13579)
    for unused in range(4):
        for channel in range(3):
            value = await b.read(0x38 + 4 * channel)
            assert value == expected[channel], (
                "input FIFO %d: got %08x expected %08x"
                % (channel, value, expected[channel])
            )
