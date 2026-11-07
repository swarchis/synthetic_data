import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.div0 = 3
        self.div1 = 3
        self.loop = 0
        self.rxd = 1
        self.cts = 1
        self.din = 0
        self.we = 0
        self.re = 0
        self.rst = 0

    async def tick(self):
        d = self.dut
        d.clk.value = 0
        d.rst.value = self.rst
        d.div0.value = self.div0
        d.div1.value = self.div1
        d.loop.value = self.loop
        d.rxd_i.value = self.rxd
        d.cts_i.value = self.cts
        d.din_i.value = self.din
        d.we_i.value = self.we
        d.re_i.value = self.re
        await Timer(5, unit="ns")
        d.clk.value = 1
        await Timer(5, unit="ns")

    async def ticks(self, count):
        for _ in range(count):
            await self.tick()

    async def reset(self):
        self.rst = 0
        self.we = 0
        self.re = 0
        self.rxd = 1
        await self.ticks(12)
        self.rst = 1


class TxModel:
    def __init__(self):
        self.c0 = 0
        self.c1 = 0
        self.done0 = 0
        self.done1 = 0
        self.prev_done1 = 0
        self.baud_count = 0
        self.baud_prev = 0
        self.baud_prev2 = 0

        self.mem = [None, None, None, None]
        self.wp = 0
        self.rp = 0
        self.wrapped = 0

        self.snapshot_empty = 1
        self.request = 0
        self.bit_count = 9
        self.prev_bit_count = 9
        self.prev_tick_busy = 0
        self.frame = None
        self.txd = 1

    def step(self, div0, div1, cts, we, din):
        empty = int(self.wp == self.rp and not self.wrapped)
        rise = self.done1 and not self.prev_done1
        bit_tick = self.baud_prev == 0 and self.baud_prev2 != 0
        busy = self.prev_bit_count != 9
        start = self.request and bit_tick

        old_c0 = self.c0
        old_c1 = self.c1
        old_done0 = self.done0
        old_done1 = self.done1
        old_baud_count = self.baud_count
        old_bit_count = self.bit_count
        old_snapshot = self.snapshot_empty

        if start:
            value = self.mem[self.rp]
            assert value is not None, "Reference transmitter read unwritten memory"
            self.frame = (1 << 9) | (value << 1)
            self.bit_count = 0
        elif bit_tick and busy:
            assert self.frame is not None
            self.frame = (self.frame >> 1) | (1 << 9)
            self.bit_count = (self.bit_count + 1) & 15

        if bit_tick:
            if busy or self.prev_tick_busy:
                # The output uses the frame register before this edge.
                if start:
                    # Save the old register below instead; this case is handled
                    # using the separately captured value in the caller logic.
                    pass
            self.snapshot_empty = empty

        # FIFO operations use the pointers and memory from before the edge.
        old_wp = self.wp
        old_rp = self.rp
        if we:
            self.mem[old_wp] = din
            self.wp = (old_wp + 1) & 3
        if start:
            self.rp = (old_rp + 1) & 3
        if we and ((old_wp + 1) & 3) == old_rp:
            self.wrapped = 1
        elif start:
            self.wrapped = 0

        self.request = int(not old_snapshot and not busy and not cts)
        self.prev_bit_count = old_bit_count

        self.done0 = int(old_c0 == div0)
        self.done1 = int(old_c1 == div1)
        self.c0 = 0 if old_done0 else (old_c0 + 1) & 255
        if old_done1:
            self.c1 = 0
        elif old_done0:
            self.c1 = (old_c1 + 1) & 255
        self.prev_done1 = old_done1
        if rise:
            self.baud_count = (old_baud_count + 1) & 3
        self.baud_prev2 = self.baud_prev
        self.baud_prev = old_baud_count

        return bit_tick, busy, start

    def full(self):
        return int(self.wp == self.rp and self.wrapped)


@cocotb.test()
async def transmitter_and_fifo_cycle_model(dut):
    b = Bench(dut)
    await b.reset()
    m = TxModel()
    rng = Random(0x51A5C)

    async def checked_tick():
        old_frame = m.frame
        old_tick_busy = m.prev_tick_busy
        bit_tick, busy, start = m.step(
            b.div0, b.div1, b.cts, b.we, b.din
        )
        if bit_tick:
            if busy or old_tick_busy:
                assert old_frame is not None
                m.txd = old_frame & 1
            else:
                m.txd = 1
            m.prev_tick_busy = int(busy)

        await b.tick()
        assert int(dut.full_o.value) == m.full(), "TX FIFO full mismatch"
        assert int(dut.txd_o.value) == m.txd, "TX serial output mismatch"

    # Initialize all four RAM entries before allowing the transmitter to run.
    for value in (0x00, 0xFF, 0x96, 0x39):
        b.we = 1
        b.din = value
        await checked_tick()
    b.we = 0
    for _ in range(250):
        await checked_tick()
    assert int(dut.full_o.value) == 1
    assert int(dut.txd_o.value) == 1

    # Drain under CTS control, then exercise writes, wraparound, overwrites,
    # simultaneous operations, and live divisor changes.
    b.cts = 0
    for _ in range(4200):
        await checked_tick()

    for cycle in range(10000):
        if cycle % 137 == 0:
            b.cts = rng.randrange(2)
        if cycle % 379 == 0:
            b.div0 = rng.randrange(1, 7)
            b.div1 = rng.randrange(1, 6)
        b.we = int(rng.randrange(100) < 4)
        b.din = rng.randrange(256)
        await checked_tick()

    b.we = 0
    b.cts = 0
    for _ in range(2500):
        await checked_tick()


async def send_external(b, value, stop=1):
    period = 80
    b.rxd = 0
    await b.ticks(period)
    for bit in range(8):
        b.rxd = (value >> bit) & 1
        await b.ticks(period)
    b.rxd = stop
    await b.ticks(period)
    b.rxd = 1
    await b.ticks(240)


async def pop_and_check(b, value):
    assert int(b.dut.empty_o.value) == 0, "RX FIFO unexpectedly empty"
    assert int(b.dut.dout_o.value) == value, "RX FIFO byte mismatch"
    b.re = 1
    await b.tick()
    b.re = 0


@cocotb.test()
async def external_receive_fifo_and_framing(dut):
    b = Bench(dut)
    await b.reset()
    await b.ticks(400)
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0

    values = (0x00, 0xA5, 0x81, 0x7E)
    for value in values:
        await send_external(b, value)
        assert int(dut.empty_o.value) == 0
    await b.ticks(4)
    assert int(dut.rts_o.value) == 1, "RX full indication missing"

    # An additional frame is discarded when the receive FIFO is full.
    await send_external(b, 0x53)
    assert int(dut.rts_o.value) == 1

    await pop_and_check(b, values[0])
    # RTS reflects the full flag from the previous cycle.
    assert int(dut.rts_o.value) == 1
    await b.tick()
    assert int(dut.rts_o.value) == 0

    # Refill the freed slot and verify FIFO wraparound and ordering.
    await send_external(b, 0xC3)
    await b.ticks(4)
    assert int(dut.rts_o.value) == 1
    for value in (values[1], values[2], values[3], 0xC3):
        await pop_and_check(b, value)
    await b.tick()
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0

    # The receiver does not reject a frame because its stop bit is low.
    await send_external(b, 0xD2, stop=0)
    await pop_and_check(b, 0xD2)
    await b.tick()
    assert int(dut.empty_o.value) == 1


@cocotb.test()
async def loopback_and_flow_control(dut):
    b = Bench(dut)
    b.loop = 1
    await b.reset()
    await b.ticks(300)

    values = (0x55, 0xAA, 0x01, 0xFE)
    b.cts = 1
    for value in values:
        b.din = value
        b.we = 1
        await b.tick()
    b.we = 0
    await b.ticks(600)
    assert int(dut.full_o.value) == 1
    assert int(dut.empty_o.value) == 1
    assert int(dut.txd_o.value) == 1

    b.cts = 0
    await b.ticks(6000)
    assert int(dut.full_o.value) == 0
    assert int(dut.rts_o.value) == 1
    for value in values:
        await pop_and_check(b, value)
    await b.tick()
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0


@cocotb.test()
async def receive_empty_reads_advance_pointer(dut):
    b = Bench(dut)
    await b.reset()
    await b.ticks(30)
    assert int(dut.empty_o.value) == 1

    # Empty reads still advance the pointer; no data value is checked.
    b.re = 1
    for index in range(4):
        await b.tick()
        assert int(dut.empty_o.value) == int(index == 3)
    b.re = 0
    await b.tick()
    assert int(dut.empty_o.value) == 1
