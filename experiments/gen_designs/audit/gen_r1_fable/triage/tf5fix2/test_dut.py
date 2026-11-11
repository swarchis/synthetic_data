import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def step(self, count=1):
        for unused in range(count):
            self.dut.PCLK.value = 1
            await Timer(5, unit="ns")
            self.dut.PCLK.value = 0
            await Timer(5, unit="ns")

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.rxd_i.value = 1
        await Timer(2, unit="ns")
        await self.step(3)
        d.PRESETn.value = 1
        await self.step(2)

    async def write(self, addr, data):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        d.PADDR.value = addr
        d.PWDATA.value = data
        await Timer(1, unit="ns")
        await self.step()
        d.PENABLE.value = 1
        await Timer(1, unit="ns")
        await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        await Timer(1, unit="ns")

    async def read(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await self.step()
        d.PENABLE.value = 1
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        await Timer(1, unit="ns")
        return value

    async def peek(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        d.PSEL.value = 0
        await Timer(1, unit="ns")
        return value

    async def receive(self, data, lcr, bad_parity=False, bad_stop=False):
        n = 5 + (lcr & 3)
        bits = [0]
        for i in range(n):
            bits.append((data >> i) & 1)
        if lcr & 8:
            parity = sum(bits[1:]) & 1
            if lcr & 32:
                parity = 0 if lcr & 16 else 1
            elif not (lcr & 16):
                parity ^= 1
            if bad_parity:
                parity ^= 1
            bits.append(parity)
        bits.append(0 if bad_stop else 1)
        for bit in bits:
            self.dut.rxd_i.value = bit
            await self.step(16)
        self.dut.rxd_i.value = 1
        await self.step(24)


def frame_bits(data, lcr):
    n = 5 + (lcr & 3)
    data_bits = [(data >> i) & 1 for i in range(n)]
    result = [0] + data_bits
    if lcr & 8:
        parity = sum(data_bits) & 1
        if lcr & 32:
            parity = 0 if lcr & 16 else 1
        elif not (lcr & 16):
            parity ^= 1
        result.append(parity)
    result += [1] * (2 if lcr & 4 else 1)
    return result


@cocotb.test()
async def registers_and_apb(dut):
    b = Bench(dut)
    await b.reset()

    defaults = {
        0x00: 0, 0x04: 0, 0x08: 1, 0x0C: 0,
        0x10: 0, 0x14: 0x60, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0x10000, 0x2C: 0,
        0x30: 0, 0xFFC: 0,
    }
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr], hex(addr)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.txd_o.value) == 1

    masks = {
        0x04: 0x07, 0x0C: 0x7F, 0x10: 0x10,
        0x1C: 0xFF, 0x20: 0xFFFF, 0x24: 0x0F,
        0x2C: 0xC1,
    }
    for addr in masks:
        for value in [0xFFFFFFFF, 0xA5A55A5A, 0, 0x12345678]:
            await b.write(addr, value)
            assert await b.peek(addr) == (value & masks[addr]), hex(addr)

    await b.write(0x1C, 0xAB)
    for addr in [0x1C, 0x1D, 0x1E, 0x1F, 0x1234501C]:
        assert await b.peek(addr) == 0xAB
    for addr in [0x18, 0x30, 0x100, 0xFFC]:
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == 0

    await b.write(0x04, 0)
    await b.write(0x0C, 0)
    await b.write(0x10, 0)
    await b.write(0x2C, 0)
    for addr in [0x08, 0x14, 0x28]:
        before = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == before

    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1C
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0xAB
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0xAB
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0

    print("AUDIT tf5 GFR before break =", hex(await b.peek(0x24)))
    await b.write(0x24, 0)
    await b.write(0x0C, 0x40)
    await Timer(1, unit="ns")
    assert int(dut.txd_o.value) == 0
    await b.write(0x10, 0x10)
    assert int(dut.txd_o.value) == 1
    assert (await b.peek(0x28) & 0x10000) == 0

    # Reset must act without a clock edge.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await b.peek(0x0C) == 0
    assert await b.peek(0x10) == 0
    assert await b.peek(0x1C) == 0
    assert await b.peek(0x14) == 0x60
    assert await b.peek(0x28) == 0x10000


@cocotb.test()
async def transmit_formats_and_timing(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x20, 1)

    cases = [
        (0x00, 0xF5), (0x01, 0xAD), (0x02, 0x96),
        (0x03, 0xA5), (0x07, 0x53), (0x0B, 0x96),
        (0x1B, 0x96), (0x2A, 0xE3), (0x3C, 0xE3),
        (0x1F, 0x80),
    ]
    for lcr, data in cases:
        await b.write(0x0C, lcr)
        await b.write(0x00, data)
        assert (await b.peek(0x28) & 0x1F00) == 0x100
        await b.step()
        assert (await b.peek(0x28) & 0x40000) != 0
        assert (await b.peek(0x14) & 0x60) == 0x20
        for bit in frame_bits(data, lcr):
            assert int(dut.txd_o.value) == bit, (lcr, data, bit)
            for unused in range(15):
                await b.step()
                assert int(dut.txd_o.value) == bit, (lcr, data, bit)
            await b.step()
        assert int(dut.txd_o.value) == 1
        assert (await b.peek(0x28) & 0x40000) == 0
        assert (await b.peek(0x14) & 0x60) == 0x60


@cocotb.test()
async def transmit_fifo_and_back_to_back(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x0C, 3)
    await b.write(0x2C, 1)
    values = [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x18, 0x33, 0xCC,
              0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80]
    for index, value in enumerate(values):
        await b.write(0x00, value)
        assert ((await b.peek(0x28) >> 8) & 31) == index + 1
    await b.write(0x00, 0xE7)
    assert ((await b.peek(0x28) >> 8) & 31) == 16

    await b.write(0x20, 1)
    await b.step()
    for value in values:
        for bit in frame_bits(value, 3):
            assert int(dut.txd_o.value) == bit
            for unused in range(15):
                await b.step()
                assert int(dut.txd_o.value) == bit
            await b.step()
    assert int(dut.txd_o.value) == 1
    assert (await b.peek(0x28) & 0x41F00) == 0

    # In single-register mode a full holding register is replaced.
    await b.write(0x20, 0)
    await b.write(0x2C, 0)
    await b.write(0x00, 0x12)
    await b.write(0x00, 0xC9)
    assert ((await b.peek(0x28) >> 8) & 31) == 1
    await b.write(0x20, 1)
    await b.step()
    for bit in frame_bits(0xC9, 3):
        assert int(dut.txd_o.value) == bit
        await b.step(16)
    assert (await b.peek(0x28) & 0x41F00) == 0


@cocotb.test()
async def receive_fifo_errors_and_status(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x20, 1)
    await b.write(0x0C, 0x1B)
    await b.write(0x2C, 1)

    await b.receive(0x55, 0x1B)
    await b.receive(0xA6, 0x1B, bad_parity=True)
    await b.receive(0x13, 0x1B, bad_stop=True)
    await b.receive(0x00, 0x1B, bad_stop=True)
    assert (await b.peek(0x28) & 31) == 4
    assert (await b.peek(0x14) & 0x9F) == 0x81
    assert await b.peek(0x00) == 0x55
    assert await b.read(0x00) == 0x55
    assert (await b.peek(0x14) & 0x9F) == 0x85
    assert await b.read(0x14) & 0x04
    assert (await b.peek(0x14) & 0x1E) == 0
    assert await b.read(0x00) == 0x1A6
    assert (await b.peek(0x14) & 0x1E) == 0x08
    assert await b.read(0x00) == 0x213
    assert (await b.peek(0x14) & 0x1E) == 0x18
    assert await b.read(0x00) == 0x600
    assert (await b.peek(0x14) & 0x81) == 0
    assert (await b.peek(0x14) & 0x18) == 0x18
    await b.read(0x14)
    assert (await b.peek(0x14) & 0x1E) == 0
    assert await b.read(0x00) == 0

    # A full FIFO discards the new character and records overrun.
    for i in range(16):
        await b.receive(i + 0x20, 0x1B)
    await b.receive(0xE2, 0x1B)
    assert (await b.peek(0x28) & 31) == 16
    assert (await b.peek(0x14) & 2) == 2
    for i in range(16):
        assert await b.read(0x00) == i + 0x20
    assert (await b.peek(0x14) & 2) == 2
    await b.write(0x14, 0xFFFFFFFF)
    assert (await b.peek(0x14) & 2) == 2
    await b.read(0x14)
    assert (await b.peek(0x14) & 2) == 0

    # Non-FIFO mode replaces the old entry on overrun.
    await b.write(0x2C, 0)
    await b.receive(0x31, 0x1B)
    await b.receive(0x72, 0x1B)
    assert (await b.peek(0x28) & 31) == 1
    assert (await b.peek(0x14) & 0x82) == 2
    assert await b.read(0x00) == 0x72


@cocotb.test()
async def receive_word_lengths_and_parity(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x20, 1)
    cases = [
        (0x00, 0xF5), (0x01, 0xA6), (0x02, 0xD9), (0x03, 0x81),
        (0x08, 0xB6), (0x19, 0xB6), (0x2A, 0xB6), (0x3B, 0xB6),
        (0x0F, 0x5A), (0x1F, 0xC3),
    ]
    for lcr, data in cases:
        await b.write(0x0C, lcr)
        await b.receive(data, lcr)
        expected = data & ((1 << (5 + (lcr & 3))) - 1)
        assert await b.read(0x00) == expected, (lcr, data)
        assert (await b.peek(0x14) & 0x1F) == 0


@cocotb.test()
async def interrupts_timeout_and_fifo_clears(dut):
    b = Bench(dut)
    await b.reset()

    # Enabling THRE interrupts while empty sets the latch.
    await b.write(0x04, 2)
    assert (await b.peek(0x28) & 0x100000) != 0
    assert await b.peek(0x08) == 2
    await b.step()
    assert int(dut.IRQ.value) == 1
    assert await b.read(0x08) == 2
    assert (await b.peek(0x28) & 0x100000) == 0
    assert await b.peek(0x08) == 1
    await b.step()
    assert int(dut.IRQ.value) == 0

    await b.write(0x20, 1)
    await b.write(0x0C, 3)
    await b.write(0x2C, 0x41)  # FIFO, trigger four
    await b.write(0x04, 7)
    await b.receive(0x21, 3)
    assert await b.peek(0x08) == 0xC1
    await b.step(660)
    assert (await b.peek(0x28) & 0x80000) != 0
    assert await b.peek(0x08) == 0xCC
    await b.step()
    assert int(dut.IRQ.value) == 1
    assert await b.read(0x08) == 0xCC
    assert await b.peek(0x08) == 0xCC
    assert await b.read(0x00) == 0x21
    assert (await b.peek(0x28) & 0x80000) == 0

    for value in [0x31, 0x32, 0x33, 0x34]:
        await b.receive(value, 3)
    assert await b.peek(0x08) == 0xC4
    await b.write(0x2C, 0x43)
    assert await b.peek(0x2C) == 0x41
    assert (await b.peek(0x28) & 31) == 0
    assert await b.peek(0x08) == 0xC1

    # Line status has priority over data available.
    await b.receive(0x44, 3, bad_stop=True)
    assert await b.peek(0x08) == 0xC6
    assert await b.read(0x14) & 8
    assert await b.peek(0x08) == 0xC1
    await b.write(0x2C, 1)  # trigger one
    assert await b.peek(0x08) == 0xC4
    await b.write(0x2C, 0)  # changing FIFOEN clears both FIFOs
    assert (await b.peek(0x28) & 31) == 0
    assert await b.peek(0x08) == 1


@cocotb.test()
async def receive_synchronizer_and_filter(dut):
    b = Bench(dut)
    await b.reset()

    for width in [0, 1, 2, 3, 7, 15]:
        dut.rxd_i.value = 1
        await b.step(20)
        await b.write(0x24, width)
        await b.step(20)
        s1 = 1
        s2 = 1
        filt = 1
        counter = 0
        pattern = (
            [0] * 1 + [1] * 4 + [0] * 2 + [1] * 5 +
            [0] * 8 + [1] * 3 + [0] * 20 + [1] * 20 +
            [0, 1] * 8 + [0] * 18 + [1] * 20
        )
        for pin in pattern:
            dut.rxd_i.value = pin
            old_s1 = s1
            old_s2 = s2
            s1 = pin
            s2 = old_s1
            if width == 0:
                filt = old_s2
                counter = 0
            elif old_s2 == filt:
                counter = 0
            elif counter + 1 >= width:
                filt = old_s2
                counter = 0
            else:
                counter += 1
            await b.step()
            expected = s2 if width == 0 else filt
            line = (await b.peek(0x28) >> 16) & 1
            assert line == expected, (width, pin, counter)

    # Loopback mux uses TXS with break control, independently of the pin.
    await b.write(0x24, 0)
    dut.rxd_i.value = 1
    await b.write(0x10, 0x10)
    await b.write(0x0C, 0x40)
    assert int(dut.txd_o.value) == 1
    assert (await b.peek(0x28) & 0x10000) == 0
    await b.write(0x0C, 0)
    assert (await b.peek(0x28) & 0x10000) != 0
