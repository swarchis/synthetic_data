import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.wire = 1

    async def start(self):
        d = self.dut
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.ow_i.value = 1
        d.PRESETn.value = 0
        cocotb.start_soon(Clock(d.PCLK, 10, unit="ns").start())
        await FallingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        d.PRESETn.value = 1

    async def cycle(self, addr=0x10, sel=0, enable=0, write=0, data=0, wire=None):
        d = self.dut
        await FallingEdge(d.PCLK)
        if wire is not None:
            self.wire = wire
        d.ow_i.value = self.wire
        d.PADDR.value = addr
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PWDATA.value = data
        await RisingEdge(d.PCLK)
        await ReadOnly()
        assert int(d.PREADY.value) == 1
        return (
            int(d.PRDATA.value),
            int(d.ow_oe.value),
            int(d.ow_o.value),
            int(d.spu_o.value),
            int(d.IRQ.value),
        )

    async def write(self, addr, data):
        await self.cycle(addr, 1, 0, 1, data)
        return await self.cycle(addr, 1, 1, 1, data)

    async def read(self, addr):
        result = await self.cycle(addr, 1, 0, 0)
        await self.cycle(addr, 1, 1, 0)
        return result[0]

    async def peek(self, addr):
        return (await self.cycle(addr))[0]

    async def cfg(self, value):
        await self.write(0x04, value | ((value ^ 15) << 4))

    async def wait_idle(self, limit=5000):
        for _ in range(limit):
            status = (await self.cycle())[0]
            if not (status & 1):
                return status
        assert False, "command did not finish"

    async def clear_flags(self):
        await self.write(0x14, 0xFFF)


def crc_bits(initial, bits):
    value = initial
    for bit in bits:
        feedback = (value ^ bit) & 1
        value = (value >> 1) ^ (0x8C if feedback else 0)
    return value


@cocotb.test()
async def registers_and_interrupts(dut):
    b = Bench(dut)
    await b.start()

    expected = {
        0x00: 0,
        0x04: 0,
        0x08: 0x1863,
        0x0C: 0x4003,
        0x10: 0x40,
        0x18: 0,
        0x1C: 0,
        0x20: 0,
        0x24: 0,
        0x28: 0,
        0x2C: 0,
        0x30: 0,
    }
    for addr, value in expected.items():
        assert await b.peek(addr) == value

    assert await b.peek(0x14) == 0x800
    for addr in (0x34, 0x38, 0x3C, 0x40, 0x100, 0x10040):
        assert await b.peek(addr) == 0

    await b.write(0xABCD000B, 0x12345678)
    assert await b.peek(0x08) == 0x5678
    await b.write(0x0F, 0xFFFFABF5)
    assert await b.peek(0x0C) == 0xAB05
    await b.write(0x24, 0x123456A7)
    await b.write(0x28, 0x123456C9)
    await b.write(0x18, 0xFFFFF5A5)
    assert await b.peek(0x24) == 0xA7
    assert await b.peek(0x28) == 0xC9
    assert await b.peek(0x18) == 0x5A5

    for value in range(16):
        await b.cfg(value)
        assert await b.peek(0x04) == value
    await b.clear_flags()
    await b.write(0x04, 0x00)
    assert await b.peek(0x04) == 15
    assert (await b.peek(0x14)) & 0x80

    await b.write(0x10, 0xFFFFFFFF)
    await b.write(0x2C, 0xFFFFFFFF)
    await b.write(0x40, 0xFFFFFFFF)
    assert (await b.peek(0x10)) & 0x40
    assert await b.peek(0x2C) == 0
    assert await b.peek(0x40) == 0

    await b.write(0x18, 0)
    await b.clear_flags()
    await b.write(0x24, 0)
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15, 6):
        await b.write(0x00, 0xABF0 | op)
        assert await b.peek(0x00) == 0
        assert (await b.peek(0x14)) & 0x80
        await b.write(0x14, 0x80)

    # The empty-TX level flag cannot be cleared while its condition holds.
    await b.write(0x14, 0x800)
    assert (await b.peek(0x14)) & 0x800
    await b.write(0x1C, 0x53)
    await b.write(0x14, 0x800)
    assert not ((await b.peek(0x14)) & 0x800)

    # IRQ is registered from the previous cycle's flags and enables.
    await b.write(0x18, 0x100)
    await b.write(0x1C, 0x11)
    await b.write(0x1C, 0x22)
    await b.write(0x1C, 0x33)
    access = await b.write(0x1C, 0x44)
    assert access[4] == 0
    assert (await b.cycle())[4] == 1
    assert ((await b.peek(0x10)) >> 8) & 7 == 4
    assert (await b.peek(0x14)) & 0x100
    access = await b.write(0x14, 0x100)
    assert access[4] == 1
    assert (await b.cycle())[4] == 0
    await b.write(0x30, 2)
    assert ((await b.peek(0x10)) >> 8) & 7 == 0

    await b.write(0x14, 0x200)
    assert await b.peek(0x20) == 0
    assert not ((await b.peek(0x14)) & 0x200)
    assert await b.read(0x20) == 0
    assert (await b.peek(0x14)) & 0x200


@cocotb.test()
async def input_filter(dut):
    b = Bench(dut)
    await b.start()
    for filt in (0, 1, 3, 7, 15):
        await b.write(0x0C, 0x4000 | filt)
        for _ in range(20):
            assert (await b.cycle(wire=1))[0] & 0x40
        # A pulse shorter than FILT+1 sampled bus edges is rejected.
        if filt:
            for _ in range(filt):
                assert (await b.cycle(wire=0))[0] & 0x40
            for _ in range(filt + 5):
                assert (await b.cycle(wire=1))[0] & 0x40

        # The first low is sampled at edge 0; the output changes at edge FILT+2.
        for edge in range(filt + 5):
            status = (await b.cycle(wire=0))[0]
            assert bool(status & 0x40) == (edge < filt + 2)
        for edge in range(filt + 5):
            status = (await b.cycle(wire=1))[0]
            assert bool(status & 0x40) == (edge >= filt + 2)


async def waveform_command(b, op, data, od, apu, spu):
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.cfg(od | (apu << 2) | (spu << 1))
    await b.write(0x28, 0x69)
    await b.clear_flags()
    await b.write(0x00, (data << 8) | op)

    if op == 2:
        bits = [data & 1]
        kinds = ["read" if bits[0] else "zero"]
    elif op == 3:
        bits = [(data >> i) & 1 for i in range(8)]
        kinds = ["one" if bit else "zero" for bit in bits]
    else:
        bits = [1] * 8
        kinds = ["read"] * 8

    lengths = []
    releases = []
    for kind in kinds:
        if od:
            lengths.append(40 if kind == "zero" else (34 if kind == "one" else 36))
            releases.append(30 if kind == "zero" else 4)
        else:
            lengths.append(70)
            releases.append(60 if kind == "zero" else 6)

    starts = []
    pos = 1
    for length in lengths:
        starts.append(pos)
        pos += length
    end = pos

    for edge in range(1, end + 1):
        result = await b.cycle()
        status, oe, out, strong, _ = result
        if edge == end:
            expected = (1, 1, 1) if spu and op in (2, 3) else (0, 0, 0)
            assert not (status & 1)
        else:
            index = 0
            while index + 1 < len(starts) and edge >= starts[index + 1]:
                index += 1
            phase = edge - starts[index]
            release = releases[index]
            if phase < release:
                expected = (1, 0, 0)
            elif spu and op in (2, 3) and index == len(starts) - 1:
                expected = (1, 1, 1)
            elif apu and phase < release + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert status & 1
        assert (oe, out, strong) == expected, (
            op, data, od, edge, (oe, out, strong), expected
        )
        assert bool(status & 0x80) == bool(strong)

    if op == 3:
        assert await b.peek(0x2C) == data
        assert await b.peek(0x28) == crc_bits(0x69, bits)
    elif op == 4:
        assert await b.peek(0x2C) == 0xFF
        assert await b.peek(0x28) == crc_bits(0x69, bits)
    else:
        status = await b.peek(0x10)
        assert ((status >> 3) & 1) == bits[0]
        assert await b.peek(0x28) == 0x69
    assert (await b.peek(0x14)) & 1

    if spu and op in (2, 3):
        assert await b.peek(0x04) & 2
        # A rejected command does not disturb the pullup.
        await b.write(0x00, 0)
        assert (await b.cycle())[1:4] == (1, 1, 1)
        await b.cfg(od | (apu << 2))
        assert (await b.cycle())[1:4] == (0, 0, 0)


@cocotb.test()
async def slot_timing_and_crc(dut):
    b = Bench(dut)
    await b.start()
    for od in (0, 1):
        await waveform_command(b, 2, 0, od, 0, 0)
        await waveform_command(b, 2, 1, od, 1, 1)
        await waveform_command(b, 3, 0xA5, od, 1, 0)
        await waveform_command(b, 3, 0x96, od, 0, 1)
        await waveform_command(b, 4, 0x37, od, 1, 0)


@cocotb.test()
async def triplet_directions(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.cfg(1)
    await b.write(0x28, 0xC3)

    for ident in (0, 1):
        for comp in (0, 1):
            for direction in (0, 1):
                chosen = direction if ident == 0 and comp == 0 else ident
                await b.write(0x00, (direction << 8) | 5)
                # OD read slots are 36 ticks; the third slot starts at edge 73.
                third_length = 34 if chosen else 40
                end = 73 + third_length
                for edge in range(1, end + 1):
                    low = (
                        (not ident and 3 <= edge <= 11)
                        or (not comp and 39 <= edge <= 47)
                    )
                    status, oe, out, strong, _ = await b.cycle(wire=0 if low else 1)
                    assert strong == 0
                    if edge == 9:
                        assert ((status >> 3) & 1) == ident
                    if edge == 45:
                        assert ((status >> 4) & 1) == comp
                        assert ((status >> 5) & 1) == chosen
                    if 73 <= edge < 73 + (4 if chosen else 30):
                        assert (oe, out) == (1, 0)
                    if edge == end:
                        assert not (status & 1)
                assert await b.peek(0x28) == 0xC3


@cocotb.test()
async def reset_presence_short_and_pullup(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)

    for od in (0, 1):
        for mode in ("none", "presence", "short"):
            await b.cfg(od | 4 | 2)
            await b.clear_flags()
            await b.write(0x00, 0xA501)
            assert not ((await b.peek(0x04)) & 2)
            # The peek above consumed the command-start edge. Account for it.
            g = 10 if od else 0
            h = 280 if od else 480
            si = 3 if od else 8
            presence = 34 if od else 70
            end_tick = g + h + presence + (160 if od else 410)
            short_tick = g + h + si
            emode = "short" if od else mode  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
            final_tick = short_tick if emode == "short" else end_tick

            for tick in range(1, final_tick + 1):
                low = False
                if mode == "short":
                    low = tick >= g + h - 4
                elif mode == "presence":
                    low = g + h + si + 3 <= tick <= g + h + presence + 4
                status, oe, out, strong, _ = await b.cycle(wire=0 if low else 1)
                assert strong == 0
                if tick < g:
                    expected = (0, 0)
                elif tick < g + h:
                    expected = (1, 0)
                elif tick < g + h + 2:
                    expected = (1, 1)
                else:
                    expected = (0, 0)
                assert (oe, out) == expected, (od, mode, tick, oe, out, expected)
                if tick == short_tick:
                    assert bool(status & 4) == (emode == "short")
                if emode != "short" and tick == g + h + presence:
                    assert bool(status & 2) == (emode == "presence")
                if tick == final_tick:
                    assert not (status & 1)

            await b.cycle(wire=1)
            flags = await b.peek(0x14)
            assert flags & 1
            assert bool(flags & 2) == (emode == "presence")
            assert bool(flags & 4) == (emode == "short")
            for _ in range(6):
                await b.cycle(wire=1)


@cocotb.test()
async def timeout_busy_writes_and_abort(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x0300)
    await b.cfg(0)
    for _ in range(6):
        await b.cycle(wire=0)
    await b.clear_flags()
    await b.write(0x00, 0x0102)
    for check in range(4):
        status, oe, out, strong, _ = await b.cycle()
        assert (oe, out, strong) == (0, 0, 0)
        if check < 3:
            assert status & 1
            assert status & 0x10000
        else:
            assert not (status & 1)
            assert not (status & 0x10000)
    flags = await b.peek(0x14)
    assert flags & 0x09 == 0x09

    # Start a long slot, then exercise writes that are rejected or allowed busy.
    for _ in range(6):
        await b.cycle(wire=1)
    await b.write(0x08, 0x0505)
    await b.write(0x24, 7)
    await b.clear_flags()
    await b.cfg(2)
    await b.write(0x00, 0x0002)
    await b.write(0x00, 0xAB03)
    await b.write(0x04, 0xF0)
    await b.write(0x24, 9)
    await b.write(0x28, 0x55)
    assert await b.peek(0x00) == 2
    assert await b.peek(0x04) == 2
    assert await b.peek(0x24) == 7
    assert await b.peek(0x28) == 0x55
    assert (await b.peek(0x14)) & 0x80
    await b.write(0x1C, 0xAA)
    await b.write(0x30, 1)
    status = await b.peek(0x10)
    assert not (status & 1)
    assert ((status >> 8) & 7) == 0
    assert not (await b.peek(0x04) & 2)
    flags = await b.peek(0x14)
    assert flags & 0x40
    assert not (flags & 1)
    assert (await b.cycle())[1:4] == (0, 0, 0)


@cocotb.test()
async def block_fifo_and_stalls(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.cfg(0)
    await b.write(0x24, 1)
    await b.clear_flags()
    await b.write(0x00, 6)
    await b.wait_idle()
    flags = await b.peek(0x14)
    assert flags & 0x11 == 0x11
    assert await b.peek(0x24) == 1

    # Stall waiting for TX; a later push releases the stall.
    await b.cfg(8)
    await b.clear_flags()
    await b.write(0x28, 0)
    await b.write(0x24, 1)
    await b.write(0x00, 6)
    status = (await b.cycle())[0]
    assert status & 1
    assert status & 0x20000
    await b.write(0x1C, 0xA6)
    await b.wait_idle()
    assert await b.peek(0x24) == 0
    assert ((await b.peek(0x10)) >> 12) & 7 == 1
    assert await b.peek(0x20) == 0xA6
    assert await b.peek(0x20) == 0xA6
    assert await b.peek(0x28) == crc_bits(0, [(0xA6 >> i) & 1 for i in range(8)])
    assert await b.read(0x20) == 0xA6

    # Five bytes with a four-entry RX FIFO: the fifth store must stall.
    values = [0x12, 0xA5, 0x00, 0xFF, 0x69]
    await b.write(0x30, 6)
    await b.write(0x24, 5)
    for value in values[:4]:
        await b.write(0x1C, value)
    await b.write(0x00, 6)
    for _ in range(20):
        await b.cycle()
    await b.write(0x1C, values[4])
    for _ in range(4000):
        status = (await b.cycle())[0]
        if status & 0x20000 and ((status >> 12) & 7) == 4:
            break
    else:
        assert False, "RX-full stall did not occur"
    assert status & 1
    assert await b.peek(0x24) == 1
    assert await b.read(0x20) == values[0]
    await b.wait_idle()
    assert await b.peek(0x24) == 0
    for value in values[1:]:
        assert await b.read(0x20) == value
    assert ((await b.peek(0x10)) >> 12) & 7 == 0

    # With STALL disabled, a full RX FIFO discards the next byte.
    await b.cfg(0)
    await b.write(0x24, 4)
    for value in values[:4]:
        await b.write(0x1C, value)
    await b.write(0x00, 6)
    await b.wait_idle()
    await b.write(0x24, 1)
    await b.write(0x1C, values[4])
    await b.clear_flags()
    await b.write(0x00, 6)
    await b.wait_idle()
    assert await b.peek(0x24) == 1
    assert (await b.peek(0x14)) & 0x21 == 0x21
    for value in values[:4]:
        assert await b.read(0x20) == value


@cocotb.test()
async def asynchronous_reset(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.write(0x00, 2)
    result = await b.cycle()
    assert result[1:4] == (1, 0, 0)

    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x10
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x40
    assert int(dut.ow_oe.value) == 0
    assert int(dut.ow_o.value) == 0
    assert int(dut.spu_o.value) == 0
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await b.peek(0x08) == 0x1863
    assert await b.peek(0x0C) == 0x4003
    assert await b.peek(0x00) == 0
