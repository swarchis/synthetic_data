import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.d = dut

    async def tick(self, n=1):
        for _ in range(n):
            await Timer(5, unit="ns")
            self.d.PCLK.value = 1
            await Timer(5, unit="ns")
            self.d.PCLK.value = 0
            await Timer(1, unit="ns")

    async def reset(self):
        self.d.PCLK.value = 0
        self.d.PRESETn.value = 0
        self.d.PSEL.value = 0
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 0
        self.d.PADDR.value = 0
        self.d.PWDATA.value = 0
        self.d.rxd_i.value = 1
        await Timer(2, unit="ns")
        await self.tick(3)
        self.d.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def write(self, addr, data):
        self.d.PSEL.value = 1
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 1
        self.d.PADDR.value = addr
        self.d.PWDATA.value = data
        await self.tick()
        self.d.PENABLE.value = 1
        await self.tick()
        self.d.PSEL.value = 0
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 0
        await Timer(1, unit="ns")

    async def peek(self, addr):
        self.d.PSEL.value = 1
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 0
        self.d.PADDR.value = addr
        await Timer(1, unit="ns")
        value = int(self.d.PRDATA.value)
        self.d.PSEL.value = 0
        await Timer(1, unit="ns")
        return value

    async def read(self, addr):
        self.d.PSEL.value = 1
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 0
        self.d.PADDR.value = addr
        await self.tick()
        self.d.PENABLE.value = 1
        await Timer(1, unit="ns")
        value = int(self.d.PRDATA.value)
        await self.tick()
        self.d.PSEL.value = 0
        self.d.PENABLE.value = 0
        await Timer(1, unit="ns")
        return value

    async def serial(self, data, lcr, bad_parity=False, bad_stop=False):
        n = 5 + (lcr & 3)
        bits = [0]
        for i in range(n):
            bits.append((data >> i) & 1)
        if lcr & 8:
            bits.append(parity(data, lcr) ^ int(bad_parity))
        bits.append(0 if bad_stop else 1)
        for bit in bits:
            self.d.rxd_i.value = bit
            await self.tick(16)
        self.d.rxd_i.value = 1
        await self.tick(24)


def parity(data, lcr):
    n = 5 + (lcr & 3)
    x = 0
    for i in range(n):
        x ^= (data >> i) & 1
    if lcr & 0x20:
        return 0 if lcr & 0x10 else 1
    return x if lcr & 0x10 else 1 - x


def frame(data, lcr):
    n = 5 + (lcr & 3)
    bits = [0]
    for i in range(n):
        bits.append((data >> i) & 1)
    if lcr & 8:
        bits.append(parity(data, lcr))
    bits.append(1)
    if lcr & 4:
        bits.append(1)
    return bits


@cocotb.test()
async def registers_and_apb(dut):
    b = Bench(dut)
    await b.reset()

    defaults = {
        0x00: 0, 0x04: 0, 0x08: 1, 0x0c: 0,
        0x10: 0, 0x14: 0x60, 0x1c: 0, 0x20: 0,
        0x24: 0, 0x28: 0x10000, 0x2c: 0,
        0x18: 0, 0x30: 0, 0xffc: 0,
    }
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr], (addr, await b.peek(addr))
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.txd_o.value) == 1

    masks = {0x04: 7, 0x0c: 0x7f, 0x10: 0x10,
             0x1c: 0xff, 0x20: 0xffff, 0x24: 0xf,
             0x2c: 0xc1}
    rng = Random(1301)
    for addr in masks:
        for value in [0xffffffff, 0, 0x55555555, 0xaaaaaaaa,
                      rng.getrandbits(32)]:
            await b.write(addr | 0xabc00000 | 3, value)
            assert await b.peek(addr | 2) == (value & masks[addr]), addr

    await b.write(0x0c, 0)
    await b.write(0x10, 0)
    await b.write(0x04, 0)
    await b.write(0x2c, 0)
    for addr in [0x08, 0x14, 0x28, 0x18, 0x30, 0x100, 0xffc]:
        before = await b.peek(addr)
        await b.write(addr, 0xffffffff)
        assert await b.peek(addr) == before, addr

    # No write without both PSEL and PENABLE.
    await b.write(0x1c, 0x39)
    dut.PADDR.value = 0x1c
    dut.PWDATA.value = 0x87
    dut.PWRITE.value = 1
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await b.tick()
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await b.tick()
    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    assert await b.peek(0x1c) == 0x39

    dut.PSEL.value = 0
    dut.PADDR.value = 0x1c
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    dut.PWRITE.value = 0
    dut.PENABLE.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x39
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x39
    dut.PSEL.value = 0

    print("GFR before break check =", hex(await b.peek(0x24)))
    import os
    if os.environ.get("FIXGFR")=="1":
        await b.write(0x24, 0)
    # Break and loopback are combinational; loopback wins at the pin.
    await b.write(0x0c, 0x40)
    assert int(dut.txd_o.value) == 0
    await b.write(0x10, 0x10)
    assert int(dut.txd_o.value) == 1
    assert (await b.peek(0x28) & 0x10000) == 0
    await b.write(0x0c, 0)
    assert (await b.peek(0x28) & 0x10000) != 0

    # Asynchronous reset, without a clock edge.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr], addr


@cocotb.test()
async def transmitter_and_fifo(dut):
    b = Bench(dut)
    await b.reset()

    # With DIV=0 the transmitter cannot consume the holding register.
    await b.write(0, 0x12)
    await b.write(0, 0x34)
    assert (await b.peek(0x28) >> 8) & 31 == 1
    assert (await b.peek(0x14) & 0x60) == 0

    # Changing FIFO mode clears both FIFOs.
    await b.write(0x2c, 1)
    assert ((await b.peek(0x28) >> 8) & 31) == 0
    values = list(range(16))
    for value in values:
        await b.write(0, value)
    await b.write(0, 0xee)
    assert ((await b.peek(0x28) >> 8) & 31) == 16

    # FIFO-full writes are discarded; check the entire transmitted sequence.
    await b.write(0x0c, 3)
    await b.write(0x20, 1)
    expected = []
    for value in values:
        expected += frame(value, 3)
    for bit in expected:
        for _ in range(16):
            await b.tick()
            assert int(dut.txd_o.value) == bit
    await b.tick()
    assert int(dut.txd_o.value) == 1
    assert (await b.peek(0x28) & 0x41f00) == 0
    assert (await b.peek(0x14) & 0x60) == 0x60

    # Exercise all word lengths and parity modes, including two stop bits.
    configs = [0x00, 0x01, 0x02, 0x03, 0x0b, 0x1a, 0x29, 0x38,
               0x07, 0x0c, 0x1f, 0x2e, 0x3d]
    data_values = [0xe5, 0x96, 0x5a]
    for lcr in configs:
        await b.write(0x20, 0)
        await b.write(0x2c, 0x05)
        await b.write(0x0c, lcr)
        for value in data_values:
            await b.write(0, value)
        await b.write(0x20, 1)
        expected = []
        for value in data_values:
            expected += frame(value, lcr)
        for bit in expected:
            for _ in range(16):
                await b.tick()
                assert int(dut.txd_o.value) == bit, (lcr, bit)
        await b.tick()
        assert int(dut.txd_o.value) == 1
        assert (await b.peek(0x28) & 0x41f00) == 0

    # Non-FIFO mode replaces a full holding register.
    await b.write(0x20, 0)
    await b.write(0x2c, 0)
    await b.write(0x0c, 3)
    await b.write(0, 0x12)
    await b.write(0, 0xa6)
    await b.write(0x20, 1)
    for bit in frame(0xa6, 3):
        for _ in range(16):
            await b.tick()
            assert int(dut.txd_o.value) == bit
    await b.tick()
    assert (await b.peek(0x14) & 0x60) == 0x60


@cocotb.test()
async def receive_formats_and_errors(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x20, 1)
    await b.write(0x2c, 1)

    configs = [0x00, 0x01, 0x02, 0x03, 0x0b, 0x1a,
               0x29, 0x38, 0x0c, 0x1f, 0x2e, 0x3d]
    for lcr in configs:
        await b.write(0x0c, lcr)
        for data in [0, 0xff, 0xa5, 0x56]:
            await b.serial(data, lcr)
            n = 5 + (lcr & 3)
            expected = data & ((1 << n) - 1)
            assert (await b.peek(0x28) & 31) == 1
            assert await b.peek(0) == expected, (lcr, data)
            assert (await b.peek(0x14) & 0x9f) == 1
            assert await b.read(0) == expected
            assert await b.peek(0) == 0

    # Flags are stored per entry; LSR flags are set when an entry becomes head.
    await b.write(0x0c, 0x1b)
    await b.serial(0x53, 0x1b)
    await b.serial(0xa6, 0x1b, bad_parity=True)
    await b.serial(0x72, 0x1b, bad_stop=True)
    assert (await b.peek(0x28) & 31) == 3
    assert (await b.peek(0x14) & 0x9f) == 0x81
    assert await b.read(0) == 0x53
    assert (await b.peek(0x14) & 0x9f) == 0x85
    assert await b.read(0x14) & 0x1e == 0x04
    assert (await b.peek(0x14) & 0x1e) == 0
    assert await b.read(0) == 0x1a6
    assert (await b.peek(0x14) & 0x1e) == 0x08
    assert await b.read(0) == 0x272
    assert (await b.peek(0x14) & 0x80) == 0
    assert (await b.read(0x14) & 0x1e) == 0x08

    # Zero data, zero stop, and no parity form a break.
    await b.write(0x0c, 3)
    await b.serial(0, 3, bad_stop=True)
    assert await b.peek(0) == 0x600
    assert (await b.peek(0x14) & 0x9f) == 0x99
    await b.write(0x2c, 3)
    assert (await b.peek(0x28) & 31) == 0
    assert (await b.peek(0x14) & 0x1e) == 0x18
    await b.read(0x14)

    # Non-FIFO overrun replaces the old entry and sets OE.
    await b.write(0x2c, 0)
    await b.serial(0x35, 3)
    await b.serial(0x79, 3)
    assert (await b.peek(0x28) & 31) == 1
    assert await b.peek(0) == 0x79
    assert (await b.peek(0x14) & 0x83) == 3
    await b.write(0x14, 0xffffffff)
    assert (await b.peek(0x14) & 2) == 2
    await b.read(0x14)
    assert (await b.peek(0x14) & 2) == 0
    assert await b.read(0) == 0x79

    # FIFO mode discards an overrun character, preserving all 16 entries.
    await b.write(0x2c, 1)
    for value in range(17):
        await b.serial(value + 0x20, 3)
    assert (await b.peek(0x28) & 31) == 16
    assert (await b.peek(0x14) & 2) == 2
    for value in range(16):
        assert await b.read(0) == value + 0x20
    assert await b.peek(0) == 0


@cocotb.test()
async def interrupts_and_timeout(dut):
    b = Bench(dut)
    await b.reset()

    # Enabling ETBEI while empty sets THRIP at the write edge.
    await b.write(0x04, 2)
    assert (await b.peek(0x28) & 0x100000) != 0
    assert await b.peek(0x08) == 2
    await b.tick()
    assert int(dut.IRQ.value) == 1
    assert await b.read(0x08) == 2
    assert await b.peek(0x08) == 1
    assert (await b.peek(0x28) & 0x100000) == 0
    await b.tick()
    assert int(dut.IRQ.value) == 0

    # A THR write clears the latch; becoming empty sets it again.
    await b.write(0, 0x5a)
    assert await b.peek(0x08) == 1
    await b.write(0x20, 1)
    await b.tick(3)
    assert (await b.peek(0x28) & 0x100000) != 0
    assert await b.peek(0x08) == 2
    await b.read(0x08)

    # Use trigger level 4 so one entry can produce a timeout.
    await b.write(0x0c, 3)
    await b.write(0x2c, 0x41)
    await b.write(0x04, 1)
    await b.serial(0x21, 3)
    await b.serial(0x43, 3)
    assert (await b.peek(0x28) & 31) == 2
    assert await b.read(0) == 0x21
    assert (await b.peek(0x28) & 0x80000) == 0

    # Reading RBR reset the timeout counter at its access edge.
    # 8N1 has LIMIT = 64 * 10 = 640 ticks.
    await b.tick(639)
    assert (await b.peek(0x28) & 0x80000) == 0
    assert await b.peek(0x08) == 0xc1
    await b.tick()
    assert (await b.peek(0x28) & 0x80000) != 0
    assert await b.peek(0x08) == 0xcc
    await b.tick()
    assert int(dut.IRQ.value) == 1

    # Data available takes priority over timeout.
    await b.write(0x2c, 1)
    assert await b.peek(0x08) == 0xc4
    await b.write(0x2c, 0x41)
    assert await b.peek(0x08) == 0xcc
    assert await b.read(0) == 0x43
    assert (await b.peek(0x28) & 0x80000) == 0
    await b.tick()
    assert int(dut.IRQ.value) == 0

    # Line status has priority over received data and is cleared by LSR read.
    await b.write(0x2c, 1)
    await b.write(0x04, 5)
    await b.write(0x0c, 0x1b)
    await b.serial(0x91, 0x1b, bad_parity=True)
    assert await b.peek(0x08) == 0xc6
    assert (await b.read(0x14) & 4) != 0
    assert await b.peek(0x08) == 0xc4
    assert await b.read(0) == 0x191
    await b.tick()
    assert await b.peek(0x08) == 0xc1


@cocotb.test()
async def receive_filter(dut):
    b = Bench(dut)
    rng = Random(273)
    for width in [0, 1, 2, 3, 7, 15]:
        await b.reset()
        await b.write(0x24, width)
        s1 = 1
        s2 = 1
        filt = 1
        count = 0
        pin = 1
        pattern = [0, 1, 0, 0, 1] + [0] * 20 + [1] * 20
        for _ in range(150):
            if rng.randrange(4) == 0:
                pin ^= 1
            pattern.append(pin)
        for pin in pattern:
            dut.rxd_i.value = pin
            old_s1 = s1
            old_s2 = s2
            s1 = pin
            s2 = old_s1
            if width == 0:
                filt = old_s2
                count = 0
            elif old_s2 == filt:
                count = 0
            elif count + 1 >= width:
                filt = old_s2
                count = 0
            else:
                count += 1
            await b.tick()
            expected = s2 if width == 0 else filt
            actual = (await b.peek(0x28) >> 16) & 1
            assert actual == expected, (width, pin, actual, expected)
