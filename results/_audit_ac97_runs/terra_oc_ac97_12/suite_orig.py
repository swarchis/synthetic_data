import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.running = False
        self.phase = 0
        self.bit = 0
        self.counter = 255
        self.codec = [0] * 256

    def set_codec(self, tag=0, slot1=0, slot2=0, slot3=0, slot4=0, slot6=0):
        slots = [slot1, slot2, slot3, slot4, 0, slot6, 0, 0, 0, 0, 0, 0]
        bits = []
        for shift in range(15, -1, -1):
            bits.append((tag >> shift) & 1)
        for value in slots:
            for shift in range(19, -1, -1):
                bits.append((value >> shift) & 1)
        self.codec = bits

    async def tick(self):
        d = self.dut
        d.clk_i.value = 0
        rising = False
        if self.running:
            if self.phase == 0:
                self.bit ^= 1
                if self.bit == 0:
                    index = (self.counter - 2) & 255
                    d.sdata_pad_i.value = self.codec[index]
                else:
                    rising = True
                    if int(d.rst_i.value) == 0:
                        self.counter = 255
                    elif int(d.suspended_o.value):
                        self.counter = 255
                    else:
                        self.counter = (self.counter + 1) & 255
                d.bit_clk_pad_i.value = self.bit
            self.phase = (self.phase + 1) % 4
        await Timer(5, unit="ns")
        d.clk_i.value = 1
        await Timer(5, unit="ns")
        return rising

    async def cycles(self, count):
        for unused in range(count):
            await self.tick()

    async def init(self, bit_clock=False):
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
        await self.cycles(8)
        d.rst_i.value = 1
        await self.cycles(8)
        self.running = bit_clock

    async def access(self, address, write=False, data=0, sel=15):
        d = self.dut
        d.wb_addr_i.value = address
        d.wb_data_i.value = data
        d.wb_sel_i.value = sel
        d.wb_we_i.value = int(write)
        d.wb_cyc_i.value = 1
        d.wb_stb_i.value = 1
        result = None
        for cycle in range(5):
            await self.tick()
            assert int(d.wb_err_o.value) == 0
            if int(d.wb_ack_o.value):
                result = int(d.wb_data_o.value) if not write else 0
                break
        assert result is not None, "Wishbone transfer did not acknowledge"
        # Keep the transfer and address stable through the end of the ACK cycle.
        await self.tick()
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        d.wb_we_i.value = 0
        await self.tick()
        return result

    async def write(self, word, data, sel=15, base=0):
        await self.access(base + 4 * word, True, data, sel)

    async def read(self, word, base=0):
        return await self.access(base + 4 * word)

    async def frame(self, check_sync=True):
        bits = []
        started = False
        for unused in range(2200):
            rising = await self.tick()
            if not rising:
                continue
            if check_sync:
                expected_sync = int(1 <= self.counter <= 16)
                assert int(self.dut.sync_pad_o.value) == expected_sync
            if self.counter == 2 and not started:
                started = True
            if started:
                bits.append(int(self.dut.sdata_pad_o.value))
                if len(bits) == 256:
                    return bits
        assert False, "Frame did not complete"


def field(bits, start, length):
    value = 0
    for bit in bits[start:start + length]:
        value = (value << 1) | bit
    return value


def slot(bits, number):
    if number == 0:
        return field(bits, 0, 16)
    return field(bits, 16 + 20 * (number - 1), 20)


@cocotb.test()
async def wishbone_handshake_model(dut):
    b = Bench(dut)
    await b.init()
    rng = Random(72415)
    rd1 = 0
    rd2 = 0
    wr1 = 0
    wr2 = 0
    ack = 0
    # Exercise arbitrary aborts, held transfers, address selection and direction changes.
    for unused in range(2500):
        cyc = rng.randrange(2)
        stb = rng.randrange(2)
        we = rng.randrange(2)
        selected = rng.randrange(3) != 0
        address = rng.randrange(32) * 4 + rng.randrange(4)
        if not selected:
            address |= rng.randrange(1, 8) << 29
        dut.wb_cyc_i.value = cyc
        dut.wb_stb_i.value = stb
        dut.wb_we_i.value = we
        dut.wb_addr_i.value = address
        dut.wb_data_i.value = rng.getrandbits(32)
        dut.wb_sel_i.value = rng.randrange(16)
        rd = rd1 and not rd2 and cyc and stb and not we
        wr = wr1 and not wr2 and cyc and stb and we
        next_ack = int((rd or wr) and cyc and stb and not ack)
        next_rd1 = int(not rd2 and cyc and stb and not we and selected)
        next_rd2 = int(rd and cyc and stb and not we)
        next_wr1 = int(not wr and cyc and stb and we and selected)
        next_wr2 = int(wr1 and cyc and stb and we)
        await b.tick()
        assert int(dut.wb_ack_o.value) == next_ack
        assert int(dut.wb_err_o.value) == 0
        rd1, rd2, wr1, wr2, ack = next_rd1, next_rd2, next_wr1, next_wr2, next_ack


@cocotb.test()
async def registers_and_aliases(dut):
    b = Bench(dut)
    await b.init()
    for word in (1, 2, 3, 4, 5, 6):
        assert await b.read(word) == 0

    rng = Random(911)
    for unused in range(40):
        occ0 = rng.getrandbits(32)
        occ1 = rng.getrandbits(32)
        icc = rng.getrandbits(32)
        mask = rng.getrandbits(32)
        # Byte selects are ignored, including a select of zero.
        await b.write(1, occ0, rng.randrange(16))
        await b.write(2, occ1, rng.randrange(16))
        await b.write(3, icc, rng.randrange(16))
        await b.write(5, mask, rng.randrange(16))
        assert await b.read(1, 0x180) == occ0
        assert await b.read(2, 0x200) == (occ1 & 0xffff)
        assert await b.read(3, 0x280) == (icc & 0xffffff)
        assert await b.read(5, 0x300) == (mask & 0x1fffffff)

    await b.write(1, 0x12345678, 0)
    assert await b.access(0x183) == 0x12345678
    # Words outside the register bank use address bits 4:2 for readback.
    assert await b.read(17) == 0x12345678
    await b.write(5, 0x13579bdf)
    assert await b.read(5) == (0x13579bdf & 0x1fffffff)
    assert await b.read(7) == (0x13579bdf & 0x1fffffff)
    assert await b.read(31) == (0x13579bdf & 0x1fffffff)

    await b.write(4, 0xffd5beef)
    assert await b.read(4) == 0x80550000
    await b.write(6, 0xffffffff)
    # Reset clears stored configuration and CRAC readable state.
    dut.rst_i.value = 0
    await b.cycles(5)
    dut.rst_i.value = 1
    await b.cycles(6)
    for word in (1, 2, 3, 4, 5, 6):
        assert await b.read(word) == 0


@cocotb.test()
async def reset_suspend_and_resume(dut):
    b = Bench(dut)
    # Count from the first system edge after reset release.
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
    await b.cycles(6)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    dut.rst_i.value = 1
    for unused in range(200):
        await b.tick()
        assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.tick()
    assert int(dut.ac97_reset_pad_o_.value) == 1
    assert int(dut.suspended_o.value) == 1
    assert (await b.read(0)) == 2

    await b.write(0, 1)
    await b.tick()
    assert int(dut.ac97_reset_pad_o_.value) == 0
    for unused in range(200):
        await b.tick()
        assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.tick()
    assert int(dut.ac97_reset_pad_o_.value) == 1

    await b.write(0, 2)
    await b.cycles(3)
    assert int(dut.sync_pad_o.value) == 1
    await b.cycles(310)

    # A clock transition wakes the link; a stopped clock suspends it again.
    dut.bit_clk_pad_i.value = 1
    await b.cycles(8)
    assert int(dut.suspended_o.value) == 0
    await b.cycles(45)
    assert int(dut.suspended_o.value) == 1
    dut.bit_clk_pad_i.value = 0
    await b.cycles(8)
    assert int(dut.suspended_o.value) == 0


@cocotb.test()
async def dma_and_interrupts(dut):
    b = Bench(dut)
    await b.init()
    # Empty output FIFOs request DMA; empty input FIFOs do not.
    await b.write(1, 0x41414141)
    await b.write(2, 0x4141)
    await b.write(3, 0x414141)
    await b.cycles(15)
    assert int(dut.dma_req_o.value) == 0x3f

    # Requests are cleared by their individual acknowledge bits.
    dut.dma_ack_i.value = 0x15
    await b.cycles(4)
    assert int(dut.dma_req_o.value) == 0x2a
    dut.dma_ack_i.value = 0
    await b.cycles(5)
    assert int(dut.dma_req_o.value) == 0x3f

    # Fill o3. A latched request remains asserted until acknowledged.
    for value in (0x11112222, 0x33334444, 0x55556666, 0x77778888):
        await b.write(8, value)
    await b.cycles(8)
    assert int(dut.dma_req_o.value) & 1
    dut.dma_ack_i.value = 1
    await b.cycles(4)
    assert (int(dut.dma_req_o.value) & 1) == 0
    dut.dma_ack_i.value = 0
    await b.cycles(8)
    assert (int(dut.dma_req_o.value) & 1) == 0

    # A fifth push sets the sticky output overrun source.
    await b.write(8, 0xabcdef01)
    await b.cycles(8)
    await b.write(5, 1 << 4)
    await b.cycles(5)
    assert int(dut.int_o.value) == 1
    status = await b.read(6)
    assert status & (1 << 4)
    # The sticky source sets the status again after a read clears it.
    await b.cycles(6)
    assert (await b.read(6)) & (1 << 4)
    dut.rst_i.value = 0
    await b.cycles(5)
    dut.rst_i.value = 1
    await b.cycles(8)
    assert await b.read(6) == 0
    assert int(dut.dma_req_o.value) == 0


@cocotb.test()
async def serial_codec_write(dut):
    b = Bench(dut)
    await b.init(bit_clock=True)
    b.set_codec(tag=0x8000)
    await b.frame()
    await b.write(4, (0x35 << 16) | 0xa65c)
    frames = []
    for unused in range(4):
        frames.append(await b.frame())
    command_seen = False
    for bits in frames:
        tag = slot(bits, 0)
        assert slot(bits, 1) == (0x35 << 12)
        assert slot(bits, 2) == (0xa65c << 4)
        for number in range(3, 13):
            assert slot(bits, number) == 0
        if tag & 0x4000:
            assert (tag & 0xe000) == 0xe000
            command_seen = True
        else:
            assert tag == 0
    assert command_seen
    await b.cycles(10)
    assert (await b.read(6)) & 2
    assert await b.read(4) == (0x35 << 16)


@cocotb.test()
async def serial_output_samples(dut):
    b = Bench(dut)
    await b.init(bit_clock=True)
    b.set_codec(tag=0)
    # o3: 16-bit, o4: 18-bit, o6: 20-bit. All require a slot request.
    await b.write(1, 0x000b0703)
    words3 = [0x56781234, 0xdef09abc, 0x13572468, 0xfacebeef]
    words4 = [0x12345, 0x23456, 0x34567, 0x05678]
    words6 = [0xabcde, 0x54321, 0x13579, 0xfedcb]
    for w in words3:
        await b.write(8, w)
    for w in words4:
        await b.write(9, w)
    for w in words6:
        await b.write(10, w)
    await b.frame()
    # Active-low request bits are all zero.
    b.set_codec(tag=0x8000, slot1=0)
    expected3 = []
    for w in words3:
        expected3.append((w & 0xffff) << 4)
        expected3.append(((w >> 16) & 0xffff) << 4)
    expected4 = [(w & 0x3ffff) << 2 for w in words4]
    expected6 = [w & 0xfffff for w in words6]
    seen3 = []
    seen4 = []
    seen6 = []
    for unused in range(7):
        bits = await b.frame()
        tag = slot(bits, 0)
        if tag & (1 << 12):
            seen3.append(slot(bits, 3))
        if tag & (1 << 11):
            seen4.append(slot(bits, 4))
        if tag & (1 << 9):
            seen6.append(slot(bits, 6))
        assert slot(bits, 5) == 0
        for number in (10, 11, 12):
            assert slot(bits, number) == 0
    assert len(seen3) >= 3
    assert len(seen4) >= 3
    assert len(seen6) >= 3
    assert seen3 == expected3[:len(seen3)]
    assert seen4 == expected4[:len(seen4)]
    assert seen6 == expected6[:len(seen6)]


@cocotb.test()
async def serial_input_samples(dut):
    b = Bench(dut)
    await b.init(bit_clock=True)
    sample3 = 0xabcde
    sample4 = 0x76543
    sample6 = 0xd3456
    b.set_codec(tag=0x9a00, slot3=sample3, slot4=sample4, slot6=sample6)
    # Establish codec readiness and slot latches before enabling channels.
    await b.frame()
    await b.frame()
    # i3: 16-bit, i4: 18-bit, i6: 20-bit; require valid tags.
    await b.write(3, 0x0b0703)
    for unused in range(11):
        await b.frame()
    expected3 = ((sample3 >> 4) << 16) | (sample3 >> 4)
    expected4 = sample4 >> 2
    expected6 = sample6
    for unused in range(4):
        assert await b.read(14) == expected3
        assert await b.read(15) == expected4
        assert await b.read(16) == expected6
