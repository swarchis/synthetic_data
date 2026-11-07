import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def step(self, count=1):
        for _ in range(count):
            self.dut.clk.value = 0
            await Timer(5, unit="ns")
            self.dut.clk.value = 1
            await Timer(5, unit="ns")

    async def init(self, div0=3, div1=4, loop=0):
        d = self.dut
        d.clk.value = 0
        d.rst.value = 0
        d.div0.value = div0
        d.div1.value = div1
        d.loop.value = loop
        d.rxd_i.value = 1
        d.cts_i.value = 1
        d.din_i.value = 0
        d.we_i.value = 0
        d.re_i.value = 0
        await self.step(12)
        d.rst.value = 1
        await self.step(40)
        assert int(d.full_o.value) == 0
        assert int(d.empty_o.value) == 1

    async def push_tx(self, byte):
        d = self.dut
        d.din_i.value = byte
        d.we_i.value = 1
        await self.step()
        d.we_i.value = 0

    async def pop_rx(self, expected=None):
        d = self.dut
        assert int(d.empty_o.value) == 0, "RX FIFO unexpectedly empty"
        if expected is not None:
            actual = int(d.dout_o.value)
            assert actual == expected, (
                "RX FIFO data mismatch: expected %02x, got %02x"
                % (expected, actual)
            )
        d.re_i.value = 1
        await self.step()
        d.re_i.value = 0

    async def send_rx(self, byte, period, stop=1, idle_bits=2):
        d = self.dut
        bits = [0]
        bits.extend((byte >> i) & 1 for i in range(8))
        bits.append(stop)
        for bit in bits:
            d.rxd_i.value = bit
            await self.step(period)
        d.rxd_i.value = 1
        await self.step(period * idle_bits)

    async def wait_tx_start(self, limit):
        for _ in range(limit):
            if int(self.dut.txd_o.value) == 0:
                return
            await self.step()
        assert False, "Timed out waiting for TX start bit"

    async def check_tx_frame(self, byte, period):
        bits = [0]
        bits.extend((byte >> i) & 1 for i in range(8))
        bits.append(1)
        for pos in range(10 * period):
            actual = int(self.dut.txd_o.value)
            expected = bits[pos // period]
            assert actual == expected, (
                "TX byte %02x, bit %d, offset %d: expected %d, got %d"
                % (byte, pos // period, pos % period, expected, actual)
            )
            if pos != 10 * period - 1:
                await self.step()

    async def assert_tx_idle(self, cycles):
        for _ in range(cycles):
            assert int(self.dut.txd_o.value) == 1, "Unexpected TX activity"
            await self.step()


@cocotb.test()
async def transmit_fifo_and_cts(dut):
    b = Bench(dut)
    await b.init(loop=1)
    period = 80

    data = [0x00, 0xA5, 0x81, 0xFF]
    for index, byte in enumerate(data):
        await b.push_tx(byte)
        assert int(dut.full_o.value) == (1 if index == 3 else 0)
    await b.assert_tx_idle(4 * period)
    assert int(dut.full_o.value) == 1

    dut.cts_i.value = 0
    await b.wait_tx_start(8 * period)
    assert int(dut.full_o.value) == 0

    # CTS must not truncate the frame that has already started.
    dut.cts_i.value = 1
    await b.check_tx_frame(data[0], period)
    await b.step()
    await b.assert_tx_idle(5 * period)

    dut.cts_i.value = 0
    for byte in data[1:]:
        await b.wait_tx_start(8 * period)
        await b.check_tx_frame(byte, period)
        await b.step()
    await b.assert_tx_idle(4 * period)

    # The looped-back frames should have filled the receive FIFO in order.
    assert int(dut.empty_o.value) == 0
    assert int(dut.rts_o.value) == 1
    for byte in data:
        await b.pop_rx(byte)
    await b.step(3)
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0


@cocotb.test()
async def transmit_fifo_wrap_and_reset(dut):
    b = Bench(dut)
    await b.init()

    # With CTS asserted there are no transmitter reads. Model the specified
    # pointer and wrapped-flag behavior, including writes while full.
    wp = 0
    rp = 0
    wrapped = 0
    for i in range(21):
        await b.push_tx((i * 53 + 7) & 255)
        wp = (wp + 1) & 3
        if wp == rp:
            wrapped = 1
        expected_full = int(wp == rp and wrapped == 1)
        assert int(dut.full_o.value) == expected_full
        assert int(dut.txd_o.value) == 1
        await b.step(2)
        assert int(dut.full_o.value) == expected_full

    # End at a full state and check the asynchronous FIFO reset.
    while wp != rp:
        await b.push_tx(0x39)
        wp = (wp + 1) & 3
        if wp == rp:
            wrapped = 1
    assert int(dut.full_o.value) == 1
    dut.rst.value = 0
    await Timer(1, unit="ns")
    assert int(dut.full_o.value) == 0
    assert int(dut.empty_o.value) == 1
    await b.step(10)
    assert int(dut.txd_o.value) == 1
    dut.rst.value = 1
    await b.step(100)
    await b.assert_tx_idle(100)


@cocotb.test()
async def receive_fifo_full_drop_and_wrap(dut):
    b = Bench(dut)
    await b.init()
    period = 80

    first = [0x96, 0x01, 0xE3, 0x5A]
    for i, byte in enumerate(first):
        await b.send_rx(byte, period)
        assert int(dut.empty_o.value) == 0
        assert int(dut.rts_o.value) == (1 if i == 3 else 0)

    # A frame received while full must be discarded.
    await b.send_rx(0xC7, period)
    assert int(dut.rts_o.value) == 1

    await b.pop_rx(first[0])
    await b.step(3)
    assert int(dut.rts_o.value) == 0
    await b.pop_rx(first[1])

    # Refill across the pointer wrap, then check ordering.
    more = [0x00, 0xFF]
    for byte in more:
        await b.send_rx(byte, period)
    assert int(dut.rts_o.value) == 1
    for byte in first[2:] + more:
        await b.pop_rx(byte)
    await b.step(3)
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0


@cocotb.test()
async def receive_different_baud_and_stop_bits(dut):
    b = Bench(dut)
    # For these settings the oversampling period is
    # (div0 + 2) * div1 clocks, and a bit is four such periods.
    for div0, div1 in [(1, 3), (7, 5), (3, 4)]:
        await b.init(div0=div0, div1=div1)
        period = 4 * (div0 + 2) * div1
        await b.step(4 * period)

        for byte, stop in [(0x55, 1), (0xAA, 1), (0x3C, 0), (0x80, 1)]:
            await b.send_rx(byte, period, stop=stop)
            await b.pop_rx(byte)
            await b.step(3)
            assert int(dut.empty_o.value) == 1
            assert int(dut.rts_o.value) == 0


@cocotb.test()
async def receive_empty_reads_and_reset(dut):
    b = Bench(dut)
    await b.init()
    period = 80

    # Reads from empty still advance the read pointer. Do not inspect the
    # FIFO data at entries that have never been written.
    dut.re_i.value = 1
    await b.step()
    dut.re_i.value = 0
    assert int(dut.empty_o.value) == 0

    # The first write advances the write pointer to the displaced read
    # pointer, setting the wrapped flag and therefore reporting full.
    await b.send_rx(0xD2, period)
    assert int(dut.empty_o.value) == 0
    assert int(dut.rts_o.value) == 1

    for _ in range(4):
        await b.pop_rx()
    await b.step(3)
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0

    await b.send_rx(0x47, period)
    assert int(dut.empty_o.value) == 0
    dut.rst.value = 0
    await Timer(1, unit="ns")
    assert int(dut.empty_o.value) == 1
    assert int(dut.full_o.value) == 0
    await b.step(12)
    dut.rst.value = 1
    await b.step(4 * period)
    assert int(dut.empty_o.value) == 1
    await b.send_rx(0xB6, period)
    await b.pop_rx(0xB6)
    await b.step(3)
    assert int(dut.empty_o.value) == 1
