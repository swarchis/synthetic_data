import cocotb
from cocotb.triggers import Timer
from random import Random


def frame_bits(tag=0, slot1=0, slot2=0, slot3=0, slot4=0, slot6=0):
    slots = [slot1, slot2, slot3, slot4, 0, slot6, 0, 0, 0, 0, 0, 0]
    bits = [(tag >> n) & 1 for n in range(15, -1, -1)]
    for value in slots:
        bits.extend((value >> n) & 1 for n in range(19, -1, -1))
    return bits


def field(bits, start, width):
    value = 0
    for bit in bits[start:start + width]:
        value = (value << 1) | bit
    return value


def slot(frame, number):
    if number == 0:
        return field(frame, 0, 16)
    return field(frame, 16 + 20 * (number - 1), 20)


class Bench:
    def __init__(self, dut, bit_running=True):
        self.dut = dut
        self.bit_running = bit_running
        self.bit_level = 0
        self.counter = 255
        self.cycles = 0
        self.reset_active = True
        self.rx_bits = frame_bits()
        self.capture = False
        self.collecting = False
        self.current = []
        self.frames = []

    async def init(self):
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
        await self.wait(12)
        d.rst_i.value = 1
        self.reset_active = False

    async def tick(self):
        d = self.dut
        await Timer(1, unit="ns")
        if self.bit_running and self.cycles % 2 == 0:
            if self.bit_level == 0:
                if self.reset_active:
                    self.counter = 255
                elif int(d.suspended_o.value):
                    self.counter = 255
                else:
                    self.counter = (self.counter + 1) & 255
                self.bit_level = 1
                d.bit_clk_pad_i.value = 1
                await Timer(1, unit="ns")
                if self.capture:
                    assert int(d.sync_pad_o.value) == (1 if 1 <= self.counter <= 16 else 0)
                    if self.counter == 2:
                        self.collecting = True
                        self.current = []
                    if self.collecting:
                        self.current.append(int(d.sdata_pad_o.value))
                        if len(self.current) == 256:
                            self.frames.append(self.current)
                            self.collecting = False
            else:
                index = (self.counter - 2) & 255
                d.sdata_pad_i.value = self.rx_bits[index]
                self.bit_level = 0
                d.bit_clk_pad_i.value = 0
                await Timer(1, unit="ns")
        else:
            await Timer(1, unit="ns")
        d.clk_i.value = 1
        await Timer(1, unit="ns")
        assert int(d.wb_err_o.value) == 0
        ack = int(d.wb_ack_o.value)
        d.clk_i.value = 0
        await Timer(1, unit="ns")
        self.cycles += 1
        return ack

    async def wait(self, count):
        for unused in range(count):
            await self.tick()

    async def write(self, addr, data, sel=15):
        d = self.dut
        d.wb_addr_i.value = addr
        d.wb_data_i.value = data
        d.wb_sel_i.value = sel
        d.wb_we_i.value = 1
        d.wb_cyc_i.value = 1
        d.wb_stb_i.value = 1
        assert await self.tick() == 0
        assert await self.tick() == 1
        assert await self.tick() == 0
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        d.wb_we_i.value = 0
        await self.tick()

    async def read(self, addr, sel=15):
        d = self.dut
        d.wb_addr_i.value = addr
        d.wb_sel_i.value = sel
        d.wb_we_i.value = 0
        d.wb_cyc_i.value = 1
        d.wb_stb_i.value = 1
        assert await self.tick() == 0
        assert await self.tick() == 1
        value = int(d.wb_data_o.value)
        assert await self.tick() == 0
        d.wb_cyc_i.value = 0
        d.wb_stb_i.value = 0
        await self.tick()
        return value

    def start_capture(self):
        self.frames = []
        self.current = []
        self.collecting = False
        self.capture = True

    async def get_frames(self, count):
        for unused in range((count + 2) * 1100):
            if len(self.frames) >= count:
                return self.frames
            await self.tick()
        assert False, "Frame capture timed out"


@cocotb.test()
async def registers_and_addressing(dut):
    b = Bench(dut)
    await b.init()
    await b.wait(20)

    for addr in (4, 8, 12, 16, 20, 24):
        assert await b.read(addr) == 0

    rng = Random(4218)
    masks = {4: 0xffffffff, 8: 0xffff, 12: 0xffffff, 20: 0x1fffffff}
    values = {4: 0, 8: 0, 12: 0, 20: 0}
    for unused in range(100):
        addr = (4, 8, 12, 20)[rng.randrange(4)]
        data = rng.getrandbits(32)
        alias = addr | (rng.randrange(1 << 18) << 7) | rng.randrange(4)
        await b.write(alias, data, rng.randrange(16))
        values[addr] = data & masks[addr]
        assert await b.read(addr, rng.randrange(16)) == values[addr]
        assert await b.read(alias) == values[addr]

    await b.write(16, 0xffd5a69b, 0)
    assert await b.read(16) == (0x80000000 | (0x55 << 16))
    await b.write(16, 0x1234beef)
    assert await b.read(16) == (0x34 << 16)

    await b.write(4, 0x96a53c71)
    assert await b.read(4) == 0x96a53c71
    assert await b.read(0x1c) == 0x96a53c71
    assert await b.read(0x7c) == 0x96a53c71
    assert await b.read(0x44) == 0x96a53c71

    await b.write(24, 0xffffffff)
    await b.write(28, 0xffffffff)
    assert await b.read(4) == 0x96a53c71

    dut.wb_addr_i.value = 0x20000004
    dut.wb_data_i.value = 0xdeadbeef
    dut.wb_we_i.value = 1
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for unused in range(8):
        assert await b.tick() == 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await b.wait(3)
    assert await b.read(4) == 0x96a53c71

    dut.rst_i.value = 0
    b.reset_active = True
    await b.wait(4)
    for addr in (4, 8, 12, 16, 20, 24):
        assert await b.read(addr) == 0
    dut.rst_i.value = 1
    b.reset_active = False


@cocotb.test()
async def handshake_equations(dut):
    b = Bench(dut)
    await b.init()
    await b.wait(8)
    rng = Random(7193)
    rd1 = 0
    rd2 = 0
    wr1 = 0
    wr2 = 0
    ack = 0

    for unused in range(2500):
        cyc = rng.randrange(2)
        stb = rng.randrange(2)
        we = rng.randrange(2)
        selected = rng.randrange(3) != 0
        addr = rng.randrange(32) * 4
        if not selected:
            addr |= 0x20000000
        dut.wb_addr_i.value = addr
        dut.wb_data_i.value = rng.getrandbits(32)
        dut.wb_sel_i.value = rng.randrange(16)
        dut.wb_cyc_i.value = cyc
        dut.wb_stb_i.value = stb
        dut.wb_we_i.value = we

        rd = rd1 and not rd2 and cyc and stb and not we
        wr = wr1 and not wr2 and cyc and stb and we
        next_ack = int(bool((rd or wr) and cyc and stb and not ack))
        next_rd1 = int(bool(not rd2 and cyc and stb and not we and selected))
        next_rd2 = int(bool(rd and cyc and stb and not we))
        next_wr1 = int(bool(not wr and cyc and stb and we and selected))
        next_wr2 = int(bool(wr1 and cyc and stb and we))
        actual = await b.tick()
        assert actual == next_ack
        rd1, rd2, wr1, wr2, ack = next_rd1, next_rd2, next_wr1, next_wr2, next_ack


@cocotb.test()
async def cold_reset_suspend_resume(dut):
    b = Bench(dut, bit_running=False)
    await b.init()
    assert int(dut.ac97_reset_pad_o_.value) == 0
    for unused in range(200):
        await b.tick()
        assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.tick()
    assert int(dut.ac97_reset_pad_o_.value) == 1
    assert int(dut.suspended_o.value) == 1
    assert await b.read(0) == 2

    await b.write(0, 1)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    for unused in range(199):
        await b.tick()
        assert int(dut.ac97_reset_pad_o_.value) == 0
    await b.tick()
    assert int(dut.ac97_reset_pad_o_.value) == 1

    await b.write(0, 2)
    assert int(dut.sync_pad_o.value) == 1
    for unused in range(190):
        await b.tick()
        assert int(dut.sync_pad_o.value) == 1
    for unused in range(100):
        await b.tick()
        if int(dut.sync_pad_o.value) == 0:
            break
    else:
        assert False, "Resume pulse did not end"


@cocotb.test()
async def output_dma_thresholds(dut):
    b = Bench(dut)
    await b.init()
    await b.wait(100)

    for channel in range(6):
        for threshold in range(4):
            for count in range(5):
                dut.dma_ack_i.value = 0x1ff
                await b.write(4, 0)
                await b.write(8, 0)
                await b.wait(5)
                config = 1 | 8 | (threshold << 4) | 0x40
                if channel < 4:
                    await b.write(4, config << (8 * channel))
                else:
                    await b.write(8, config << (8 * (channel - 4)))
                for index in range(count):
                    await b.write(0x20 + 4 * channel, 0x12340000 + index)
                await b.wait(5)
                dut.dma_ack_i.value = 0
                await b.wait(5)
                if count == 0:
                    active = True
                else:
                    status = (count - 1) & 3
                    active = (threshold == 0 and status < 3) or (
                        threshold == 1 and status < 2
                    ) or (threshold == 2 and status == 0)
                expected = (1 << channel) if active else 0
                assert int(dut.dma_req_o.value) == expected
                dut.dma_ack_i.value = 1 << channel
                await b.wait(3)
                assert int(dut.dma_req_o.value) == 0
                dut.dma_ack_i.value = 0
                await b.wait(5)
                assert int(dut.dma_req_o.value) == expected

    dut.dma_ack_i.value = 0x1ff
    await b.write(4, 0)
    await b.write(8, 0)
    await b.wait(4)
    await b.write(4, 0x79)
    dut.dma_ack_i.value = 0
    await b.wait(5)
    assert int(dut.dma_req_o.value) & 1
    for index in range(4):
        await b.write(0x20, index)
    await b.wait(5)
    assert int(dut.dma_req_o.value) & 1
    dut.dma_ack_i.value = 1
    await b.wait(3)
    assert (int(dut.dma_req_o.value) & 1) == 0
    dut.dma_ack_i.value = 0
    await b.wait(5)
    assert (int(dut.dma_req_o.value) & 1) == 0


@cocotb.test()
async def interrupt_status_and_mask(dut):
    b = Bench(dut)
    await b.init()
    await b.wait(30)
    await b.write(20, 1 << 2)
    await b.write(4, 0x39)
    await b.wait(10)
    assert int(dut.int_o.value) == 1
    assert (await b.read(24)) & (1 << 2)
    await b.wait(5)
    assert (await b.read(24)) & (1 << 2)

    await b.write(4, 0)
    await b.wait(8)
    await b.read(24)
    await b.wait(5)
    assert await b.read(24) == 0
    await b.wait(3)
    assert int(dut.int_o.value) == 0

    await b.write(20, 1 << 4)
    await b.write(4, 0x09)
    await b.wait(5)
    for index in range(5):
        await b.write(0x20, 0xa5000000 + index)
    await b.wait(8)
    assert int(dut.int_o.value) == 1
    assert (await b.read(24)) & (1 << 4)
    await b.wait(5)
    assert (await b.read(24)) & (1 << 4)
    await b.write(20, 0)
    await b.wait(4)
    assert int(dut.int_o.value) == 0


@cocotb.test()
async def codec_command_frames(dut):
    b = Bench(dut)
    await b.init()
    await b.write(16, (0x35 << 16) | 0xa69c)
    await b.wait(3500)
    b.start_capture()
    frames = await b.get_frames(3)
    for frame in frames:
        assert slot(frame, 1) == (0x35 << 12)
        assert slot(frame, 2) == 0xa69c0
        for number in (3, 4, 5, 6, 7, 8, 9, 10, 11, 12):
            assert slot(frame, number) == 0
        assert slot(frame, 0) == 0

    b.start_capture()
    await b.write(16, (0x62 << 16) | 0x17e3)
    frames = await b.get_frames(4)
    found = False
    for frame in frames:
        tag = slot(frame, 0)
        assert (tag & 0x03ff) == 0
        if tag & 0x4000:
            assert (tag & 0xe000) == 0xe000
            assert slot(frame, 1) == (0x62 << 12)
            assert slot(frame, 2) == 0x17e30
            found = True
    assert found, "No codec write command appeared in a frame"


@cocotb.test()
async def audio_fifo_frames(dut):
    b = Bench(dut)
    await b.init()
    await b.write(16, 0)
    await b.wait(3500)

    samples = []
    for channel in range(6):
        pair = [
            (0x13579 + channel * 0x1111) & 0xfffff,
            (0xace01 - channel * 0x1234) & 0xfffff,
        ]
        samples.append(pair)

    config = 0x0b
    await b.write(4, 0x0b0b0b0b)
    await b.write(8, 0x0b0b)
    await b.write(12, 0x0b0b0b)
    for channel in range(6):
        for value in samples[channel]:
            await b.write(0x20 + channel * 4, 0xf0000000 | value)

    received = [0x12345, 0xabcde, 0x5a7c3]
    tag = 0x8000 | 0x1000 | 0x0800 | 0x0200
    b.rx_bits = frame_bits(tag=tag, slot1=0, slot3=received[0],
                           slot4=received[1], slot6=received[2])
    b.start_capture()
    frames = await b.get_frames(8)

    slot_numbers = [3, 4, 6, 7, 8, 9]
    tag_bits = [12, 11, 9, 8, 7, 6]
    for channel in range(6):
        observed = []
        for frame in frames:
            if slot(frame, 0) & (1 << tag_bits[channel]):
                observed.append(slot(frame, slot_numbers[channel]))
        assert observed == samples[channel]

    for channel in range(3):
        for unused in range(4):
            assert await b.read(0x38 + 4 * channel) == received[channel]
