import cocotb
from cocotb.triggers import Timer
from random import Random


def pack_slots(slots):
    bits = []
    for k, value in enumerate(slots):
        width = 16 if k == 0 else 20
        bits.extend((value >> j) & 1 for j in range(width - 1, -1, -1))
    return bits


def unpack_slots(bits):
    result = []
    pos = 0
    for k in range(13):
        width = 16 if k == 0 else 20
        part = bits[pos:pos + width]
        pos += width
        if None in part:
            result.append(None)
        else:
            value = 0
            for bit in part:
                value = (value << 1) | bit
            result.append(value)
    return result


class Bench:
    async def setup(self, dut):
        self.d = dut
        self.rng = Random(973041)
        self.n = 0
        self.running = True
        self.bit = 0
        self.c = 255
        self.sync_beat = None
        self.rx = [0] * 13
        self.rx_active = [0] * 256
        self.tx_bits = None
        self.frames = []

        self.rd1 = self.rd2 = self.wr1 = self.wr2 = self.ack = 0
        self.pending_reg = False
        self.pending_data = 0
        self.force = self.resume_req = 0

        self.ps = self.cold_count = self.pad = 0
        self.b1 = self.b2 = self.toggled = 0
        self.idle = self.suspended = 0
        self.sync_resume = self.resume_count = 0

        dut.clk_i.value = 0
        dut.rst_i.value = 0
        dut.bit_clk_pad_i.value = 0
        dut.sdata_pad_i.value = 0
        dut.wb_addr_i.value = 0
        dut.wb_data_i.value = 0
        dut.wb_sel_i.value = 0
        dut.wb_we_i.value = 0
        dut.wb_cyc_i.value = 0
        dut.wb_stb_i.value = 0
        dut.dma_ack_i.value = 0
        await self.reset()

    async def reset(self):
        self.d.wb_cyc_i.value = 0
        self.d.wb_stb_i.value = 0
        self.d.wb_we_i.value = 0
        self.d.dma_ack_i.value = 0
        self.d.rst_i.value = 0
        self.c = 255
        self.ps = self.cold_count = self.pad = 0
        self.idle = 0
        self.sync_resume = 0
        self.tx_bits = None
        await self.cycles(12)
        self.d.rst_i.value = 1
        await self.cycles(8)

    async def step(self):
        d = self.d
        reset = not int(d.rst_i.value)

        # Bit edges are three ns before system rising edges. Each bit-clock
        # half-period is four complete system periods.
        await Timer(2, unit="ns")
        bit_rise = False
        if self.running and self.n % 4 == 0:
            self.bit ^= 1
            if self.bit:
                bit_rise = True
                old_c = self.c
                self.sync_beat = int(old_c <= 15)
                self.c = 255 if reset or self.suspended else (old_c + 1) & 255
                if reset or self.suspended:
                    self.tx_bits = None
                elif self.c == 2:
                    self.tx_bits = []
                    self.rx_active = pack_slots(self.rx)
            else:
                j = (self.c - 2) & 255
                d.sdata_pad_i.value = self.rx_active[j]
            d.bit_clk_pad_i.value = self.bit

        await Timer(3, unit="ns")
        if bit_rise and self.tx_bits is not None:
            v = d.sdata_pad_o.value
            self.tx_bits.append(int(v) if v.is_resolvable else None)
            if len(self.tx_bits) == 256:
                self.frames.append(unpack_slots(self.tx_bits))
                self.tx_bits = None

        cyc = int(d.wb_cyc_i.value)
        stb = int(d.wb_stb_i.value)
        we = int(d.wb_we_i.value)
        addr = int(d.wb_addr_i.value)
        selected = (addr >> 29) == 0
        rd = self.rd1 and not self.rd2 and cyc and stb and not we
        wr = self.wr1 and not self.wr2 and cyc and stb and we

        next_ack = int(bool((rd or wr) and cyc and stb and not self.ack))
        next_rd1 = int(bool(not self.rd2 and cyc and stb and not we and selected))
        next_rd2 = int(bool(rd and cyc and stb and not we))
        next_wr1 = int(bool(not wr and cyc and stb and we and selected))
        next_wr2 = int(bool(self.wr1 and cyc and stb and we))

        csr_write = self.pending_reg and ((addr >> 2) & 7) == 0
        next_force = int(bool(csr_write and (self.pending_data & 1)))
        next_resume_req = int(bool(csr_write and (self.pending_data & 2)))
        next_pending_reg = bool(wr and ((addr >> 2) & 31) < 8)
        next_pending_data = int(d.wb_data_i.value)

        tick = self.ps == 49
        next_ps = 0 if reset or self.force or tick else self.ps + 1
        if reset or self.force:
            next_cold_count = 0
            next_pad = 0
        else:
            next_cold_count = self.cold_count
            if tick and self.cold_count != 4:
                next_cold_count += 1
            next_pad = 1 if self.cold_count == 4 else self.pad

        next_suspended = int(self.idle == 33)
        next_idle = 0 if reset or self.toggled else min(33, self.idle + 1)
        next_toggled = self.b1 ^ self.b2
        next_b1, next_b2 = self.bit, self.b1

        if reset:
            next_sync_resume = 0
        elif self.resume_count == 5:
            next_sync_resume = 0
        elif self.suspended and self.resume_req:
            next_sync_resume = 1
        else:
            next_sync_resume = self.sync_resume
        if not self.sync_resume:
            next_resume_count = 0
        elif tick:
            next_resume_count = (self.resume_count + 1) & 15
        else:
            next_resume_count = self.resume_count

        d.clk_i.value = 1
        await Timer(1, unit="ns")

        self.rd1, self.rd2 = next_rd1, next_rd2
        self.wr1, self.wr2 = next_wr1, next_wr2
        self.ack = next_ack
        self.pending_reg = next_pending_reg
        self.pending_data = next_pending_data
        self.force, self.resume_req = next_force, next_resume_req
        self.ps, self.cold_count, self.pad = next_ps, next_cold_count, next_pad
        self.idle, self.suspended = next_idle, next_suspended
        self.b1, self.b2, self.toggled = next_b1, next_b2, next_toggled
        self.sync_resume, self.resume_count = next_sync_resume, next_resume_count

        # The initial idle clocks initialize the non-reset handshake registers.
        if self.n > 16:
            assert int(d.wb_ack_o.value) == self.ack, f"Wishbone ACK timing, cycle {self.n}"
            assert int(d.wb_err_o.value) == 0, "Wishbone ERR must always be zero"
            assert int(d.ac97_reset_pad_o_.value) == self.pad, (
                f"Cold-reset timing, cycle {self.n}"
            )
            assert int(d.suspended_o.value) == self.suspended, (
                f"Suspend detector timing, cycle {self.n}"
            )
            if self.sync_beat is not None:
                expected_sync = self.sync_beat | self.sync_resume
                assert int(d.sync_pad_o.value) == expected_sync, (
                    f"SYNC timing, cycle {self.n}, counter {self.c}"
                )

        await Timer(4, unit="ns")
        d.clk_i.value = 0
        self.n += 1

    async def cycles(self, count):
        for unused in range(count):
            await self.step()

    def drive_bus(self, addr, data=0, write=False, sel=15, cyc=1, stb=1):
        self.d.wb_addr_i.value = addr
        self.d.wb_data_i.value = data
        self.d.wb_sel_i.value = sel
        self.d.wb_we_i.value = int(write)
        self.d.wb_cyc_i.value = cyc
        self.d.wb_stb_i.value = stb

    async def access(self, addr, data=0, write=False, sel=15, known=True):
        self.drive_bus(addr, data, write, sel)
        for unused in range(8):
            await self.step()
            if int(self.d.wb_ack_o.value):
                value = self.d.wb_data_o.value
                result = int(value) if known and not write else None
                # Retain address through the delayed write/pop edge.
                self.d.wb_cyc_i.value = 0
                self.d.wb_stb_i.value = 0
                await self.step()
                return result
        assert False, f"Wishbone timeout at address {addr:#x}"

    async def write(self, word, value, sel=15, alias=0):
        await self.access((word << 2) | alias, value, True, sel)

    async def read(self, word, alias=0, known=True):
        return await self.access((word << 2) | alias, known=known)

    async def frame(self):
        count = len(self.frames)
        for unused in range(2300):
            await self.step()
            if len(self.frames) != count:
                return self.frames[-1]
        assert False, "AC-link frame timeout"

    async def stable_ints(self):
        await self.read(6)
        await self.cycles(5)
        return await self.read(6)


async def register_tests(b):
    for word in range(6):
        assert await b.read(word) == 0, f"Reset register {word}"
    assert await b.read(6) == 0
    assert int(b.d.int_o.value) == 0
    assert int(b.d.dma_req_o.value) == 0

    expected = [0] * 6
    masks = [0, 0xffffffff, 0xffff, 0xffffff, 0x807f0000, 0x1fffffff]

    def disabled_byte():
        return (b.rng.randrange(256) & 0xf2) | (b.rng.randrange(3) << 2)

    for iteration in range(72):
        word = 1 + iteration % 5
        if word in (1, 2, 3):
            value = sum(disabled_byte() << (8 * k) for k in range(4))
        else:
            value = b.rng.getrandbits(32)
        alias = (b.rng.randrange(1 << 22) << 7) | b.rng.randrange(4)
        await b.write(word, value, sel=iteration & 15, alias=alias)
        expected[word] = value & masks[word]

        for target in (word, 1 + b.rng.randrange(5)):
            candidates = [
                target + 8 * k for k in range(4)
                if target + 8 * k not in (14, 15, 16)
            ]
            read_word = b.rng.choice(candidates)
            alias = (b.rng.randrange(1 << 22) << 7) | b.rng.randrange(4)
            got = await b.read(read_word, alias=alias)
            assert got == expected[target], (
                f"Register/alias {read_word}: {got:#x} != {expected[target]:#x}"
            )

    # Writes to unmapped words and INTS must not modify the stored registers.
    for word in (6, 7, 14, 15, 16, 17, 18, 19, 20, 21, 31):
        await b.write(word, b.rng.getrandbits(32), sel=0)
    for word in range(1, 6):
        assert await b.read(word) == expected[word]

    # Read mux operates even without CYC/STB or a selected address.
    b.drive_bus(0xe0000004, cyc=0, stb=0)
    await b.cycles(3)
    assert int(b.d.wb_data_o.value) == expected[1]
    b.drive_bus(0xe000001c, cyc=0, stb=0)
    await b.cycles(3)
    assert int(b.d.wb_data_o.value) == expected[1], "Read mux hold at index 7"

    # Isolated unselected accesses neither acknowledge nor write.
    b.drive_bus(0x60000004, 0xffffffff, True)
    await b.cycles(7)
    assert int(b.d.wb_ack_o.value) == 0
    b.drive_bus(0x60000004, cyc=0, stb=0)
    await b.cycles(3)
    assert await b.read(1) == expected[1]

    # Exercise all CYC/STB/WE combinations, including interrupted handshakes,
    # using only ignored write destinations.
    for unused in range(110):
        b.drive_bus(
            (31 << 2) | b.rng.choice((0, 0x20000000, 0xa0000000)),
            b.rng.getrandbits(32),
            bool(b.rng.randrange(2)),
            b.rng.randrange(16),
            b.rng.randrange(2),
            b.rng.randrange(2),
        )
        await b.step()
    b.drive_bus(31 << 2, cyc=0, stb=0)
    await b.cycles(5)

    # Consecutive writes: WR1 is primed in the last cycle of the first write.
    # The immediately following unselected write is explicitly permitted.
    first = 0x82428202
    second = 0xabcd8242
    b.drive_bus(4, first, True)
    for unused in range(8):
        await b.step()
        if int(b.d.wb_ack_o.value):
            break
    else:
        assert False, "First consecutive write timed out"
    await b.step()  # Commit first write, retaining its address.
    b.drive_bus(0x80000008, second, True, sel=0)
    await b.step()
    assert int(b.d.wb_ack_o.value) == 1, "Fast consecutive-write ACK"
    b.d.wb_cyc_i.value = 0
    b.d.wb_stb_i.value = 0
    await b.step()
    await b.cycles(2)
    assert await b.read(1) == first
    assert await b.read(2) == (second & 0xffff)


async def reset_suspend_tests(b):
    await b.reset()
    await b.cycles(220)
    assert int(b.d.ac97_reset_pad_o_.value) == 1

    for gap in (31, 97, 213):
        await b.write(0, 1)
        await b.cycles(gap)
    await b.cycles(220)
    assert int(b.d.ac97_reset_pad_o_.value) == 1

    # Stop in a low-SYNC portion of a frame with the bit clock low.
    for unused in range(2300):
        if b.bit == 0 and 100 <= b.c <= 120:
            break
        await b.step()
    else:
        assert False, "Could not choose suspend point"
    b.running = False
    await b.cycles(50)
    assert int(b.d.suspended_o.value) == 1
    assert await b.read(0) == 2
    assert int(b.d.sync_pad_o.value) == 0

    await b.write(0, 2)
    await b.cycles(4)
    assert int(b.d.sync_pad_o.value) == 1, "Resume must assert SYNC"
    await b.cycles(310)
    assert int(b.d.sync_pad_o.value) == 0, "Resume pulse must end"
    assert int(b.d.suspended_o.value) == 1

    b.running = True
    await b.cycles(25)
    assert int(b.d.suspended_o.value) == 0
    assert await b.read(0) == 0
    await b.write(0, 2)  # Resume when awake must not create a wake pulse.
    await b.cycles(80)


async def fifo_status_tests(b):
    b.rx = [0] * 13
    for mode in range(3):
        for threshold in range(4):
            await b.reset()
            byte = 1 | (mode << 2) | (threshold << 4) | 0x40
            await b.write(1, byte * 0x01010101)
            await b.write(2, byte * 0x0101)
            await b.cycles(6)
            assert int(b.d.dma_req_o.value) == 0x3f

            for occupancy in range(6):
                if occupancy:
                    for channel in range(6):
                        await b.write(8 + channel, b.rng.getrandbits(32))
                    await b.cycles(5)

                status = (occupancy - 1) & 3
                edge = occupancy == 0
                level = edge or (
                    status < 3 if threshold == 0 else
                    status < 2 if threshold == 1 else
                    status == 0 if threshold == 2 else False
                )
                request = 0x3f if level else 0
                sticky = sum(1 << (4 + 3 * k) for k in range(6)) if occupancy == 5 else 0
                levels = sum(1 << (2 + 3 * k) for k in range(6)) if level else 0

                # ACK clears even a continuously asserted request condition.
                b.d.dma_ack_i.value = 0x1ff
                await b.cycles(3)
                assert int(b.d.dma_req_o.value) == 0
                b.d.dma_ack_i.value = 0
                await b.cycles(4)
                assert int(b.d.dma_req_o.value) == request, (
                    f"DMA: mode={mode}, TH={threshold}, occupancy={occupancy}"
                )

                partial_ack = b.rng.randrange(64)
                b.d.dma_ack_i.value = partial_ack
                await b.cycles(3)
                assert int(b.d.dma_req_o.value) == (request & ~partial_ack)
                b.d.dma_ack_i.value = 0
                await b.cycles(4)
                assert int(b.d.dma_req_o.value) == request

                got = await b.stable_ints()
                assert got == (levels | sticky), (
                    f"INTS: mode={mode}, TH={threshold}, occupancy={occupancy}, "
                    f"got={got:#x}, expected={(levels | sticky):#x}"
                )

                mask = b.rng.getrandbits(29)
                await b.write(5, mask)
                await b.cycles(4)
                assert int(b.d.int_o.value) == int(bool(mask & (levels | sticky)))

            # Requests are sticky until acknowledged, even after EN is removed.
            before = int(b.d.dma_req_o.value)
            await b.write(1, 0)
            await b.write(2, 0)
            await b.cycles(5)
            assert int(b.d.dma_req_o.value) == before
            assert await b.stable_ints() == sum(1 << (4 + 3 * k) for k in range(6))
            b.d.dma_ack_i.value = 0x1ff
            await b.cycles(3)
            assert int(b.d.dma_req_o.value) == 0
            b.d.dma_ack_i.value = 0

    # Empty input pops are not blocked. Only 16-bit input mode reports empty.
    await b.reset()
    await b.write(3, 0x00090501)
    await b.cycles(5)
    for word in (14, 15, 16):
        await b.read(word, known=False)
    await b.write(3, 0)
    await b.cycles(5)
    assert await b.stable_ints() == (1 << 21), "Input FIFO empty-mode quirk"


async def audio_test(b, second=False):
    b.rx = [0] * 13
    await b.reset()
    address = 0x35 if not second else 0x6a
    write_data = 0x9ac5 if not second else 0x36b7
    await b.write(4, (address << 16) | write_data)

    # Flush unreset receive/handshake/shift registers and the initial command.
    for unused in range(4):
        await b.frame()

    modes = [0, 1, 2, 0, 1, 2] if not second else [2, 0, 1, 2, 0, 1]
    input_modes = [0, 1, 2] if not second else [2, 0, 1]
    srs = 0 if second else 1
    out_bytes = [1 | (srs << 1) | (m << 2) | 0x30 for m in modes]
    in_bytes = [1 | (srs << 1) | (m << 2) | 0x70 for m in input_modes]
    await b.write(1, sum(out_bytes[k] << (8 * k) for k in range(4)))
    await b.write(2, out_bytes[4] | (out_bytes[5] << 8))
    await b.write(3, sum(in_bytes[k] << (8 * k) for k in range(3)))

    sample_queues = []
    for channel, mode in enumerate(modes):
        words = [
            b.rng.getrandbits(32),
            0x80017ffe ^ (channel * 0x1020304),
            0xfffc0001 ^ (channel * 0x10011),
            b.rng.getrandbits(32),
        ]
        samples = []
        for value in words:
            await b.write(8 + channel, value)
            if mode == 0:
                samples.extend(((value & 0xffff) << 4, ((value >> 16) & 0xffff) << 4))
            elif mode == 1:
                samples.append((value & 0x3ffff) << 2)
            else:
                samples.append(value & 0xfffff)
        sample_queues.append(samples)

    await b.frame()  # Return exactly at a completed-frame boundary.
    output_slots = [3, 4, 6, 7, 8, 9]
    tag_bits = [12, 11, 9, 8, 7, 6]
    request_bits = [11, 10, 8, 7, 6, 5]
    input_slots = [3, 4, 6]
    input_tag_bits = [12, 11, 9]
    previous_enable = [False] * 6
    held_samples = [0] * 6
    received = [[], [], []]

    request_masks = [0x3f, 0x15, 0x2a, 0, 0x3f, 0]
    ready_sequence = [1, 0, 1, 0, 1, 0] if second else [1] * 6

    for frame_index in range(6):
        ready = ready_sequence[frame_index]
        wanted = 0 if second else request_masks[frame_index]
        valid_inputs = 0 if second else (7 if frame_index < 4 else 0)

        rx = [0] * 13
        rx[0] = ready << 15
        for k in range(3):
            if valid_inputs & (1 << k):
                rx[0] |= 1 << input_tag_bits[k]
        rx[1] = 0xfffff
        for k in range(6):
            if wanted & (1 << k):
                rx[1] &= ~(1 << request_bits[k])
        rx[2] = 0xa65b0
        for k, slot in enumerate(input_slots):
            rx[slot] = b.rng.getrandbits(20)
        # Exercise ignored slots as well.
        for slot in (5, 7, 8, 9, 10, 11, 12):
            rx[slot] = b.rng.getrandbits(20)
        b.rx = rx

        tx = await b.frame()
        tag = sum((1 << tag_bits[k]) for k in range(6) if previous_enable[k])
        if tag:
            tag |= 0x8000
        assert tx[0] == tag, (
            f"Audio tag, pass={second}, frame={frame_index}: {tx[0]} != {tag:#x}"
        )
        assert tx[1] == address << 12, "Codec address slot"
        assert tx[2] == write_data << 4, "Codec data slot"
        for k, slot in enumerate(output_slots):
            assert tx[slot] == held_samples[k], (
                f"PCM output slot {slot}, mode {modes[k]}, frame {frame_index}: "
                f"{tx[slot]} != {held_samples[k]:#x}"
            )
        for slot in (5, 10, 11, 12):
            assert tx[slot] == 0, f"Reserved output slot {slot}"

        for k in range(6):
            enabled = bool(ready and (not srs or (wanted & (1 << k))))
            previous_enable[k] = enabled
            if enabled:
                held_samples[k] = sample_queues[k].pop(0)

        for k in range(3):
            if ready and (not srs or (valid_inputs & (1 << k))):
                received[k].append(rx[input_slots[k]])

    await b.cycles(5)
    if not second:
        assert int(b.d.dma_req_o.value) == 0x180, "Full input FIFOs request DMA"

    for k, mode in enumerate(input_modes):
        samples = received[k]
        if mode == 0:
            words = [
                ((samples[j + 1] >> 4) << 16) | (samples[j] >> 4)
                for j in range(0, len(samples) - 1, 2)
            ]
        elif mode == 1:
            words = [sample >> 2 for sample in samples]
        else:
            words = samples
        for expected in words:
            got = await b.read(14 + k)
            assert got == expected, (
                f"PCM input channel {k}, mode {mode}: {got:#x} != {expected:#x}"
            )


async def codec_tests(b):
    b.rx = [0] * 13
    await b.reset()
    await b.write(4, (0x27 << 16) | 0xc39a)
    for unused in range(4):
        await b.frame()
    await b.read(6)
    await b.write(5, 1)

    rx = [0] * 13
    rx[0] = 0x8000
    rx[2] = 0x5a9c0
    b.rx = rx
    await b.write(4, 0x80000000 | (0x59 << 16) | 0x24e7)

    saw_read_tag = False
    last = None
    for unused in range(6):
        last = await b.frame()
        assert last[1] == (1 << 19) | (0x59 << 12)
        assert last[2] == 0x24e70
        assert not (last[0] & 0x2000), "Read command must not mark slot 2 valid"
        if last[0] & 0x4000:
            saw_read_tag = True
            assert last[0] & 0x8000
    assert saw_read_tag, "Codec read never appeared in the transmit tag"
    assert last[0] == 0, "Codec read request did not finish"
    assert await b.read(4) == 0x80595a9c, "Codec readback data/address"
    assert int(b.d.int_o.value) == 1
    status = await b.read(6)
    assert status & 1, "Missing codec-read completion"
    await b.cycles(5)
    assert int(b.d.int_o.value) == 0, "Read-done interrupt must clear"

    await b.write(5, 2)
    await b.write(4, (0x12 << 16) | 0xe731)
    saw_write_tag = False
    for unused in range(4):
        last = await b.frame()
        assert last[1] == 0x12000
        assert last[2] == 0xe7310
        if last[0] & 0x6000:
            assert (last[0] & 0xe000) == 0xe000
            saw_write_tag = True
    assert saw_write_tag, "Codec write never appeared in the transmit tag"
    assert last[0] == 0
    assert await b.read(4) == 0x00125a9c, "Writes must preserve last codec read data"
    assert int(b.d.int_o.value) == 1
    assert (await b.read(6)) & 2
    await b.cycles(5)
    assert int(b.d.int_o.value) == 0

    # The write-data register and shift datapath have no reset. All readable
    # command fields do reset, but slot 2 must retain the last written payload.
    b.rx = [0] * 13
    await b.reset()
    assert await b.read(4) == 0
    for unused in range(3):
        last = await b.frame()
    assert last[0] == 0
    assert last[1] == 0
    assert last[2] == 0xe7310, "Codec write-data register must survive reset"
    for slot in (3, 4, 5, 6, 7, 8, 9, 10, 11, 12):
        assert last[slot] == 0


@cocotb.test()
async def ac97_comprehensive(dut):
    b = Bench()
    await b.setup(dut)
    await register_tests(b)
    await reset_suspend_tests(b)
    await fifo_status_tests(b)
    await audio_test(b)
    await audio_test(b, second=True)
    await codec_tests(b)
