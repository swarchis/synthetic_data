import cocotb
from cocotb.triggers import Timer


async def step(dut, count=1):
    for _ in range(count):
        dut.PCLK.value = 0
        await Timer(5, unit="ns")
        dut.PCLK.value = 1
        await Timer(5, unit="ns")


async def reset(dut):
    dut.PCLK.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    await step(dut, 3)
    dut.PRESETn.value = 1
    await Timer(2, unit="ns")


async def write(dut, addr, data):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await step(dut)
    dut.PENABLE.value = 1
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")


async def peek(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    dut.PSEL.value = 0
    await Timer(1, unit="ns")
    return value


async def read(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await step(dut)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    await Timer(1, unit="ns")
    return value


def parity_bit(data, n, lcr):
    x = 0
    for i in range(n):
        x ^= (data >> i) & 1
    if lcr & 0x20:
        return 0 if lcr & 0x10 else 1
    return x if lcr & 0x10 else 1 - x


def frame_bits(data, lcr):
    n = 5 + (lcr & 3)
    bits = [0]
    for i in range(n):
        bits.append((data >> i) & 1)
    if lcr & 8:
        bits.append(parity_bit(data, n, lcr))
    bits.append(1)
    if lcr & 4:
        bits.append(1)
    return bits


async def send_rx(dut, data, lcr, bad_parity=False, stop=1):
    n = 5 + (lcr & 3)
    bits = [0]
    for i in range(n):
        bits.append((data >> i) & 1)
    if lcr & 8:
        p = parity_bit(data, n, lcr)
        bits.append(p ^ int(bad_parity))
    bits.append(stop)
    for bit in bits:
        dut.rxd_i.value = bit
        await step(dut, 16)
    dut.rxd_i.value = 1
    await step(dut, 20)


@cocotb.test()
async def registers_and_apb(dut):
    await reset(dut)
    expected = {
        0x00: 0, 0x04: 0, 0x08: 1, 0x0C: 0, 0x10: 0,
        0x14: 0x60, 0x18: 0, 0x1C: 0, 0x20: 0, 0x24: 0,
        0x28: 0x10000, 0x2C: 0, 0x30: 0, 0xFFC: 0,
    }
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    for addr in expected:
        assert await peek(dut, addr) == expected[addr]

    fields = [(0x04, 7), (0x0C, 0x7F), (0x10, 0x10),
              (0x1C, 0xFF), (0x20, 0xFFFF), (0x24, 0xF),
              (0x2C, 0xC1)]
    for addr, mask in fields:
        for value in [0xFFFFFFFF, 0, 0xA5A55A5A, 0x13579BDF]:
            await write(dut, addr, value)
            assert await peek(dut, addr) == (value & mask)

    await write(dut, 0xABC0101F, 0x123456AB)
    assert await peek(dut, 0x1C) == 0xAB
    assert await peek(dut, 0xFFFE001D) == 0xAB

    for addr in [0x08, 0x14, 0x28, 0x18, 0x30, 0xFFC]:
        before = await peek(dut, addr)
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == before

    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x1C
    dut.PWDATA.value = 0x55
    await step(dut)
    assert await peek(dut, 0x1C) == 0xAB

    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x1C
    dut.PWDATA.value = 0x33
    await step(dut)
    dut.PSEL.value = 0
    assert await peek(dut, 0x1C) == 0xAB

    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0

    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0x14) == 0x60
    assert await peek(dut, 0x28) == 0x10000
    await step(dut, 2)
    dut.PRESETn.value = 1


@cocotb.test()
async def transmit_formats_and_fifo(dut):
    formats = [0, 1, 2, 3, 7, 8, 0x19, 0x2A, 0x3B, 0x3F]
    for lcr in formats:
        await reset(dut)
        await write(dut, 0x0C, lcr)
        await write(dut, 0x2C, 1)
        values = [0xA6, 0x59, 0xE3]
        for value in values:
            await write(dut, 0, value)
        assert ((await peek(dut, 0x28)) >> 8) & 31 == 3
        assert (await peek(dut, 0x14)) & 0x60 == 0
        await write(dut, 0x20, 1)
        await step(dut)
        assert int(dut.txd_o.value) == 0
        assert (await peek(dut, 0x28)) & (1 << 18)
        for value in values:
            for bit in frame_bits(value, lcr):
                for _ in range(16):
                    assert int(dut.txd_o.value) == bit
                    await step(dut)
        assert int(dut.txd_o.value) == 1
        assert (await peek(dut, 0x28)) & ((1 << 18) | (31 << 8)) == 0
        assert (await peek(dut, 0x14)) & 0x60 == 0x60

    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 1)
    for value in range(17):
        await write(dut, 0, value)
    assert ((await peek(dut, 0x28)) >> 8) & 31 == 16
    await write(dut, 0x20, 1)
    await step(dut)
    for value in range(16):
        for bit in frame_bits(value, 3):
            for _ in range(16):
                assert int(dut.txd_o.value) == bit
                await step(dut)
    assert (await peek(dut, 0x28)) & ((31 << 8) | (1 << 18)) == 0

    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0, 0x12)
    await write(dut, 0, 0xA5)
    assert ((await peek(dut, 0x28)) >> 8) & 31 == 1
    await write(dut, 0x20, 1)
    await step(dut)
    for bit in frame_bits(0xA5, 3):
        for _ in range(16):
            assert int(dut.txd_o.value) == bit
            await step(dut)

    await reset(dut)
    await write(dut, 0x2C, 1)
    await write(dut, 0, 0x44)
    await write(dut, 0x2C, 5)
    assert ((await peek(dut, 0x28)) >> 8) & 31 == 0
    assert await peek(dut, 0x2C) == 1
    await write(dut, 0, 0x77)
    await write(dut, 0x2C, 0)
    assert ((await peek(dut, 0x28)) >> 8) & 31 == 0


@cocotb.test()
async def receive_formats_and_errors(dut):
    for lcr in [0, 1, 2, 3, 8, 0x19, 0x2A, 0x3B, 0x3F]:
        await reset(dut)
        await write(dut, 0x0C, lcr)
        await write(dut, 0x20, 1)
        await send_rx(dut, 0xD6, lcr)
        n = 5 + (lcr & 3)
        assert (await peek(dut, 0x28)) & 31 == 1
        assert (await peek(dut, 0x14)) & 0x1F == 1
        assert await read(dut, 0) == (0xD6 & ((1 << n) - 1))
        assert await peek(dut, 0) == 0

    await reset(dut)
    await write(dut, 0x0C, 0x1B)
    await write(dut, 0x2C, 1)
    await write(dut, 0x20, 1)
    await send_rx(dut, 0x35, 0x1B)
    await send_rx(dut, 0xA6, 0x1B, bad_parity=True)
    await send_rx(dut, 0x42, 0x1B, stop=0)
    await send_rx(dut, 0, 0x1B, stop=0)
    assert (await peek(dut, 0x28)) & 31 == 4
    assert (await peek(dut, 0x14)) & 0x9F == 0x81

    assert await read(dut, 0) == 0x35
    assert (await peek(dut, 0x14)) & 0x1F == 0x05
    assert await read(dut, 0x14) & 0x1F == 0x05
    assert (await peek(dut, 0x14)) & 0x1F == 1
    assert await read(dut, 0) == 0x1A6
    assert (await peek(dut, 0x14)) & 0x1F == 0x09
    assert await read(dut, 0x14) & 0x1F == 0x09
    assert await read(dut, 0) == 0x242
    assert (await peek(dut, 0x14)) & 0x1F == 0x19
    assert await read(dut, 0) == 0x600
    assert (await peek(dut, 0x14)) & 0x9F == 0x18
    await read(dut, 0x14)
    assert (await peek(dut, 0x14)) & 0x1F == 0


@cocotb.test()
async def receive_overrun_and_clears(dut):
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x20, 1)
    await send_rx(dut, 0x12, 3)
    await send_rx(dut, 0xE5, 3)
    assert (await peek(dut, 0x28)) & 31 == 1
    assert (await peek(dut, 0x14)) & 3 == 3
    assert await read(dut, 0) == 0xE5
    assert (await peek(dut, 0x14)) & 2
    await write(dut, 0x14, 0xFFFFFFFF)
    assert (await peek(dut, 0x14)) & 2
    await read(dut, 0x14)
    assert (await peek(dut, 0x14)) & 2 == 0

    await write(dut, 0x2C, 1)
    for value in range(17):
        await send_rx(dut, value + 32, 3)
    assert (await peek(dut, 0x28)) & 31 == 16
    assert (await peek(dut, 0x14)) & 2
    for value in range(16):
        assert await read(dut, 0) == value + 32
    assert await read(dut, 0) == 0
    assert (await peek(dut, 0x14)) & 2

    await send_rx(dut, 0, 3, stop=0)
    assert (await peek(dut, 0x14)) & 0x1A == 0x1A
    await write(dut, 0x2C, 3)
    assert (await peek(dut, 0x28)) & 31 == 0
    assert (await peek(dut, 0x14)) & 0x1A == 0x1A
    assert await peek(dut, 0x2C) == 1


@cocotb.test()
async def interrupts_and_timeout(dut):
    await reset(dut)
    await write(dut, 0x04, 2)
    assert (await peek(dut, 0x28)) & (1 << 20)
    assert await peek(dut, 0x08) == 2
    await step(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x08) == 2
    assert (await peek(dut, 0x28)) & (1 << 20) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x08) == 1

    await write(dut, 0, 0x55)
    assert (await peek(dut, 0x28)) & (1 << 20) == 0
    await write(dut, 0x20, 1)
    await step(dut, 4)
    assert (await peek(dut, 0x28)) & (1 << 20)
    assert await peek(dut, 0x08) == 2

    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 0x41)
    await write(dut, 0x04, 7)
    await write(dut, 0x20, 1)
    await send_rx(dut, 0x41, 3)
    assert await peek(dut, 0x08) == 0xC2
    await step(dut, 600)
    assert (await peek(dut, 0x28)) & (1 << 19) == 0
    await step(dut, 60)
    assert (await peek(dut, 0x28)) & (1 << 19)
    assert await peek(dut, 0x08) == 0xCC
    assert await read(dut, 0x08) == 0xCC
    assert (await peek(dut, 0x28)) & (1 << 20)

    for value in [0x42, 0x43, 0x44]:
        await send_rx(dut, value, 3)
    assert await peek(dut, 0x08) == 0xC4
    await send_rx(dut, 0x55, 3, stop=0)
    print("AUDIT tp2 after bad-stop char: IIR", hex(await peek(dut, 0x08)), "LSR", hex(await peek(dut, 0x14)), "FSR", hex(await peek(dut, 0x28)))
    for k in range(4):
        v = await read(dut, 0)
        print("AUDIT tp2 popped", hex(v), "-> IIR", hex(await peek(dut, 0x08)), "LSR", hex(await peek(dut, 0x14)), "RBR head", hex(await peek(dut, 0)))
    assert False, "AUDIT stop"

    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x14) & 8
    assert await peek(dut, 0x08) == 0xC4
    for value in [0x41, 0x42, 0x43, 0x44, 0x255]:
        assert await read(dut, 0) == value
    assert await peek(dut, 0x08) == 0xC2
    assert await read(dut, 0x08) == 0xC2
    await step(dut)
    assert await peek(dut, 0x08) == 0xC1
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def receive_filter_and_pin_control(dut):
    for width in [0, 1, 2, 3, 7, 15]:
        await reset(dut)
        await write(dut, 0x24, width)
        s1 = 1
        s2 = 1
        filt = 1
        counter = 0
        pattern = ([0] * 2 + [1] * 3 + [0] * 20 + [1] * 5 +
                   [0] * 4 + [1] * 25 + [0] * 17 + [1] * 25)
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
            await step(dut)
            expected = s2 if width == 0 else filt
            assert ((await peek(dut, 0x28)) >> 16) & 1 == expected

    await reset(dut)
    await write(dut, 0x0C, 0x40)
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x10, 0x10)
    assert int(dut.txd_o.value) == 1
    assert ((await peek(dut, 0x28)) >> 16) & 1 == 0
    await write(dut, 0x0C, 0)
    assert int(dut.txd_o.value) == 1
    assert ((await peek(dut, 0x28)) >> 16) & 1 == 1
    await write(dut, 0x10, 0)
    dut.rxd_i.value = 0
    await step(dut, 3)
    assert ((await peek(dut, 0x28)) >> 16) & 1 == 0


@cocotb.test()
async def internal_loopback(dut):
    await reset(dut)
    await write(dut, 0x0C, 0x1B)
    await write(dut, 0x10, 0x10)
    await write(dut, 0x2C, 1)
    await write(dut, 0x20, 2)
    for value in [0x00, 0xA5, 0xFF, 0x36]:
        await write(dut, 0, value)
    for _ in range(2000):
        await step(dut)
        assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28)) & 31 == 4
    for value in [0x00, 0xA5, 0xFF, 0x36]:
        assert await read(dut, 0) == value
    assert (await peek(dut, 0x14)) & 0x1F == 0
