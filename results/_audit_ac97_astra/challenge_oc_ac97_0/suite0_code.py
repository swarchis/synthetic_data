import cocotb
from cocotb.triggers import Timer
from random import Random


def packet(tag=0, slots=None):
    values = [tag]
    slots = slots or {}
    for k in range(1, 13):
        values.append(slots.get(k, 0))
    result = values[0]
    for value in values[1:]:
        result = (result << 20) | (value & 0xfffff)
    return result


def unpack(value):
    return [(value >> 240) & 0xffff] + [
        (value >> (20 * (12 - k))) & 0xfffff for k in range(1, 13)
    ]


class Bench:
    def __init__(self, dut):
        self.d = dut
        self.cycles = 0
        self.bit = 0
        self.counter = 255
        self.running = True
        self.check_sync = True
        self.rx_next = 0
        self.rx_current = 0
        self.bits = None
        self.frames = []

    async def step(self, count=1):
        d = self.d
        for unused in range(count):
            rising_bit = False
            expected_sync = None
            if self.running and self.cycles and self.cycles % 4 == 0:
                self.bit ^= 1
                if self.bit:
                    old_counter = self.counter
                    if not int(d.rst_i.value):
                        self.counter = 255
                    elif int(d.suspended_o.value):
                        self.counter = 255
                    else:
                        self.counter = (self.counter + 1) & 255
                    expected_sync = int(old_counter <= 15)
                    rising_bit = True
                    if self.counter == 2:
                        self.rx_current = self.rx_next
                        self.bits = []
                else:
                    j = (self.counter - 2) & 255
                    d.sdata_pad_i.value = (self.rx_current >> (255 - j)) & 1
                d.bit_clk_pad_i.value = self.bit

            await Timer(1, unit="ns")
            if rising_bit:
                if self.check_sync:
                    assert int(d.sync_pad_o.value) == expected_sync, "SYNC frame timing"
                if self.bits is not None:
                    v = d.sdata_pad_o.value
                    self.bits.append(int(v) if v.is_resolvable else None)
                    if len(self.bits) == 256:
                        result = None
                        if all(x is not None for x in self.bits):
                            result = 0
                            for x in self.bits:
                                result = (result << 1) | x
                        self.frames.append((result, self.rx_current))
                        self.bits = None
            await Timer(4, unit="ns")
            d.clk_i.value = 1
            await Timer(5, unit="ns")
            assert int(d.wb_err_o.value) == 0, "Wishbone error must stay low"
            d.clk_i.value = 0
            self.cycles += 1

    async def reset(self):
        self.d.rst_i.value = 0
        self.d.wb_cyc_i.value = 0
        self.d.wb_stb_i.value = 0
        self.d.dma_ack_i.value = 0
        self.counter = 255
        self.bits = None
        await self.step(12)
        self.d.rst_i.value = 1

    async def start(self):
        d = self.d
        d.clk_i.value = 0
        d.bit_clk_pad_i.value = 0
        d.sdata_pad_i.value = 0
        d.wb_data_i.value = 0
        d.wb_addr_i.value = 0
        d.wb_sel_i.value = 0
        d.wb_we_i.value = 0
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        d.dma_ack_i.value = 0
        d.rst_i.value = 0
        await self.reset()

    async def access(self, word, data=None, sel=15, alias=0, known=True):
        d = self.d
        d.wb_addr_i.value = (word << 2) | alias
        d.wb_sel_i.value = sel
        d.wb_we_i.value = int(data is not None)
        d.wb_data_i.value = 0 if data is None else data
        d.wb_cyc_i.value = 1
        d.wb_stb_i.value = 1
        answer = None
        for unused in range(8):
            await self.step()
            if int(d.wb_ack_o.value):
                if data is None and known:
                    answer = int(d.wb_data_o.value)
                break
        else:
            assert False, "Wishbone ACK timeout"
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        # Keep the address through the deferred write/pop edge.
        await self.step(3)
        assert int(d.wb_ack_o.value) == 0
        return answer

    async def write(self, word, data, sel=15, alias=0):
        await self.access(word, data, sel, alias)

    async def read(self, word, alias=0, known=True):
        return await self.access(word, alias=alias, known=known)

    async def frame(self):
        n = len(self.frames)
        for unused in range(2100):
            await self.step()
            if len(self.frames) != n:
                return self.frames[-1]
        assert False, "AC-link frame timeout"


@cocotb.test()
async def registers_reset_and_power_management(dut):
    b = Bench(dut)
    await b.start()

    for n in range(1, 202):
        await b.step()
        assert int(dut.ac97_reset_pad_o_.value) == int(n == 201), (
            "Cold-reset release must occur on system edge 201"
        )
    assert int(dut.suspended_o.value) == 0
    for word in (0, 1, 2, 3, 4, 5, 6):
        assert await b.read(word) == 0

    rng = Random(11903)
    expected = {1: 0, 2: 0, 3: 0, 5: 0}
    masks = {1: 0xffffffff, 2: 0xffff, 3: 0xffffff, 5: 0x1fffffff}
    for iteration in range(45):
        word = (1, 2, 3, 5)[iteration % 4]
        data = rng.getrandbits(32)
        if word in (1, 2, 3):
            # Avoid reserved sample modes in every configuration byte.
            data &= 0xf3f3f3f3
            for byte in range(4):
                data |= rng.randrange(3) << (8 * byte + 2)
        alias = (rng.randrange(1 << 22) << 7) | rng.randrange(4)
        await b.write(word, data, sel=iteration % 16, alias=alias)
        expected[word] = data & masks[word]
        assert await b.read(word, alias=alias) == expected[word]

        # No transaction is required for the registered read-data mux.
        dut.wb_addr_i.value = word << 2
        await b.step(2)
        assert int(dut.wb_data_o.value) == expected[word]
        dut.wb_addr_i.value = 7 << 2
        await b.step(2)
        assert int(dut.wb_data_o.value) == expected[word]

    # Upper word addresses alias the register read mux, but not its writes.
    for word in (17, 18, 19, 21, 25, 26, 27, 29):
        await b.write(word, 0xffffffff)
        assert await b.read(word) == expected[word & 7]

    # An unselected transaction cannot start after an idle interval.
    for we in (0, 1):
        dut.wb_addr_i.value = 0x20000004
        dut.wb_data_i.value = 0
        dut.wb_we_i.value = we
        dut.wb_cyc_i.value = 1
        dut.wb_stb_i.value = 1
        for unused in range(7):
            await b.step()
            assert int(dut.wb_ack_o.value) == 0
        dut.wb_cyc_i.value = 0
        dut.wb_stb_i.value = 0
        await b.step(4)
    assert await b.read(1) == expected[1]

    await b.reset()
    await b.step(4)
    for word in (1, 2, 3, 4, 5, 6):
        assert await b.read(word) == 0
    assert int(dut.dma_req_o.value) == 0
    assert int(dut.int_o.value) == 0
    await b.step(210)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    await b.write(0, 1)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.step(190)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.step(15)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # Stop in a low-SYNC portion of a frame.
    while b.counter < 30 or b.counter > 220:
        await b.step()
    b.running = False
    await b.step(45)
    assert int(dut.suspended_o.value) == 1
    assert await b.read(0) == 2
    assert int(dut.sync_pad_o.value) == 0
    b.check_sync = False
    await b.write(0, 2)
    assert int(dut.sync_pad_o.value) == 1
    await b.step(180)
    assert int(dut.sync_pad_o.value) == 1
    await b.step(125)
    assert int(dut.sync_pad_o.value) == 0
    b.running = True
    await b.step(20)
    assert int(dut.suspended_o.value) == 0


def level_condition(th, status, edge):
    return bool(edge or (
        status < 3 if th == 0 else
        status < 2 if th == 1 else
        status == 0 if th == 2 else False
    ))


@cocotb.test()
async def fifo_thresholds_dma_and_sticky_interrupts(dut):
    b = Bench(dut)
    await b.start()
    for th in range(4):
        await b.reset()
        cfg = 0x41 | (th << 4)
        await b.write(1, cfg * 0x01010101)
        await b.write(2, cfg * 0x0101)
        counts = [0, 1, 2, 3, 4, 5]
        for ch, count in enumerate(counts):
            for n in range(count):
                await b.write(8 + ch, 0xa5010000 | (ch << 8) | n)
        await b.step(8)

        expected_dma = 0
        expected_ints = 0
        for ch, count in enumerate(counts):
            active = level_condition(th, (count - 1) & 3, count == 0)
            if active:
                expected_dma |= 1 << ch
                expected_ints |= 1 << (2 + 3 * ch)
            if count > 4:
                expected_ints |= 1 << (4 + 3 * ch)

        # ACK clears even a still-active request. After it drops, the
        # two-stage qualification reasserts only currently active channels.
        dut.dma_ack_i.value = 0x1ff
        await b.step(5)
        assert int(dut.dma_req_o.value) == 0
        dut.dma_ack_i.value = 0
        await b.step(5)
        assert int(dut.dma_req_o.value) == expected_dma

        await b.read(6)
        await b.step(6)
        assert await b.read(6) == expected_ints
        await b.step(5)
        assert await b.read(6) == expected_ints

        await b.write(5, 0x1fffffff)
        await b.step(5)
        assert int(dut.int_o.value) == int(expected_ints != 0)
        await b.write(5, 0)
        await b.step(3)
        assert int(dut.int_o.value) == 0

        # Disable channels: latched DMA requests survive until acknowledged.
        old_requests = int(dut.dma_req_o.value)
        await b.write(1, 0)
        await b.write(2, 0)
        await b.step(6)
        assert int(dut.dma_req_o.value) == old_requests
        dut.dma_ack_i.value = 0x1ff
        await b.step(3)
        assert int(dut.dma_req_o.value) == 0
        dut.dma_ack_i.value = 0
        await b.step(5)
        assert int(dut.dma_req_o.value) == 0
        await b.read(6)
        await b.step(5)
        assert await b.read(6) == (1 << 19)

    await b.reset()
    await b.step(8)
    # Empty input FIFO reads are legal; data is unspecified, but underrun
    # sources become sticky even with the channels disabled.
    for word in (14, 15, 16):
        await b.read(word, known=False)
    await b.step(5)
    underruns = (1 << 21) | (1 << 24) | (1 << 27)
    assert await b.read(6) == underruns
    await b.step(5)
    assert await b.read(6) == underruns


@cocotb.test()
async def pcm_serial_transmit_and_receive(dut):
    b = Bench(dut)
    await b.start()
    await b.write(4, 0x0035a69c)
    # Initialize every no-reset serial stage before checking whole frames.
    for unused in range(3):
        await b.frame()

    modes = [0, 1, 2, 0, 1, 2]
    slots = [3, 4, 6, 7, 8, 9]
    tagbits = [12, 11, 9, 8, 7, 6]
    cfgs = [3 | (mode << 2) for mode in modes]
    await b.write(1, sum(cfgs[k] << (8 * k) for k in range(4)))
    await b.write(2, cfgs[4] | (cfgs[5] << 8))
    # Input modes: packed 16-bit, 18-bit, and 20-bit; all require tags.
    await b.write(3, 0x0b0703)
    rng = Random(4319)
    expected = []
    for ch, mode in enumerate(modes):
        samples = []
        for unused in range(2):
            word = rng.getrandbits(32)
            await b.write(8 + ch, word)
            if mode == 0:
                samples.extend([(word & 0xffff) << 4, (word >> 16) << 4])
            elif mode == 1:
                samples.append((word & 0x3ffff) << 2)
            else:
                samples.append(word & 0xfffff)
        expected.append(samples)

    saved = None
    received_counts = [0, 0, 0]
    sent_counts = [0] * 6
    b.rx_next = packet(0x9a00, {1: 0, 3: 0xabcde, 4: 0x51237, 6: 0xe184b})
    for frame_index in range(8):
        tx, rx = await b.frame()
        assert tx is not None, "Initialized output frame contains unknown bits"
        out = unpack(tx)
        incoming = unpack(rx)
        assert out[1] == 0x35000
        assert out[2] == 0xa69c0
        for slot in (5, 10, 11, 12):
            assert out[slot] == 0
        assert (out[0] & 0x043f) == 0
        assert bool(out[0] & 0x8000) == bool(out[0] & 0x7fc0)

        for ch, slot in enumerate(slots):
            if out[0] & (1 << tagbits[ch]):
                assert expected[ch], "Spurious output slot-valid tag"
                want = expected[ch].pop(0)
                assert out[slot] == want, (
                    f"Output channel {ch}: {out[slot]:05x} != {want:05x}"
                )
                sent_counts[ch] += 1

        if incoming[0] & 0x8000:
            for ch, slot, tagbit in ((0, 3, 12), (1, 4, 11), (2, 6, 9)):
                if not (incoming[0] & (1 << tagbit)):
                    continue
                sample = incoming[slot]
                received_counts[ch] += 1
                if ch == 0:
                    half = sample >> 4
                    if saved is None:
                        saved = half
                    else:
                        assert await b.read(14) == (half << 16) | saved
                        saved = None
                elif ch == 1:
                    assert await b.read(15) == sample >> 2
                else:
                    assert await b.read(16) == sample

        # Vary tags and every bit of the receive payload. The driver records
        # which packet actually started, so bus accesses may cross a boundary.
        tags = 0x8000
        for bit in (12, 11, 9):
            if rng.randrange(4):
                tags |= 1 << bit
        b.rx_next = packet(tags, {
            1: 0,
            3: rng.getrandbits(20),
            4: rng.getrandbits(20),
            6: rng.getrandbits(20),
        })

    assert all(not q for q in expected), "Enabled output samples were not transmitted"
    assert sent_counts == [4, 2, 2, 4, 2, 2]
    assert all(n >= 2 for n in received_counts)


@cocotb.test()
async def codec_register_commands(dut):
    b = Bench(dut)
    await b.start()
    b.rx_next = packet(0x8000, {2: 0xd39a0})
    await b.write(5, 3)
    await b.write(4, 0x005ac17e, sel=0)
    saw_write = False
    for unused in range(4):
        tx, rx = await b.frame()
        if tx is None:
            continue
        values = unpack(tx)
        assert values[1] == 0x5a000
        assert values[2] == 0xc17e0
        if values[0] & 0x4000:
            assert values[0] & 0x2000
            assert values[0] & 0x8000
            saw_write = True
    assert saw_write, "Codec write command never appeared in tag"
    assert await b.read(4) == 0x005a0000
    status = await b.read(6)
    assert status & 3 == 2
    await b.step(5)
    assert int(dut.int_o.value) == 0

    await b.write(4, 0xffa61234)
    saw_read = False
    for unused in range(4):
        tx, rx = await b.frame()
        assert tx is not None
        values = unpack(tx)
        assert values[1] == 0xa6000
        assert values[2] == 0x12340
        if values[0] & 0x4000:
            saw_read = True
            assert not (values[0] & 0x2000)
            assert values[0] & 0x8000
    assert saw_read, "Codec read command never appeared in tag"
    assert await b.read(4) == 0x8026d39a
    assert int(dut.int_o.value) == 1
    assert (await b.read(6)) & 3 == 1
    await b.step(5)
    assert int(dut.int_o.value) == 0

    # The last read data persists across writes; command/address fields do not.
    await b.write(4, 0x001700fe)
    assert await b.read(4) == 0x0017d39a
    await b.reset()
    assert await b.read(4) == 0
    # Write-data storage has no reset, and still occupies the invalid slot 2.
    for unused in range(2):
        tx, rx = await b.frame()
    assert tx is not None
    values = unpack(tx)
    assert values[1] == 0
    assert values[2] == 0x00fe0
    assert values[0] & 0x6000 == 0
