import cocotb
from cocotb.triggers import Timer
from random import Random


async def settle():
    await Timer(1, unit="ns")


async def edge(dut):
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    dut.PCLK.value = 0
    await Timer(5, unit="ns")


async def cycles(dut, count):
    for _ in range(count):
        await edge(dut)


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    await settle()
    await cycles(dut, 3)
    dut.PRESETn.value = 1
    await settle()


async def write(dut, addr, value):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = value
    await settle()
    await edge(dut)
    dut.PENABLE.value = 1
    await settle()
    await edge(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await settle()


async def read(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await settle()
    setup_value = int(dut.PRDATA.value)
    await edge(dut)
    dut.PENABLE.value = 1
    await settle()
    value = int(dut.PRDATA.value)
    await edge(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    await settle()
    return value


async def peek(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await settle()
    value = int(dut.PRDATA.value)
    dut.PSEL.value = 0
    await settle()
    return value


def parity(data, nbits, lcr):
    x = 0
    for bit in range(nbits):
        x ^= (data >> bit) & 1
    if lcr & 0x20:
        return 0 if lcr & 0x10 else 1
    return x if lcr & 0x10 else 1 - x


def frame(data, lcr):
    nbits = 5 + (lcr & 3)
    bits = [0]
    for bit in range(nbits):
        bits.append((data >> bit) & 1)
    if lcr & 8:
        bits.append(parity(data, nbits, lcr))
    bits.append(1)
    if lcr & 4:
        bits.append(1)
    return bits


async def send_rx(dut, data, lcr, bad_parity=False, bad_stop=False):
    nbits = 5 + (lcr & 3)
    bits = [0]
    for bit in range(nbits):
        bits.append((data >> bit) & 1)
    if lcr & 8:
        bits.append(parity(data, nbits, lcr) ^ int(bad_parity))
    bits.append(0 if bad_stop else 1)
    for bit in bits:
        dut.rxd_i.value = bit
        await cycles(dut, 16)
    dut.rxd_i.value = 1
    await cycles(dut, 24)


@cocotb.test()
async def registers_and_apb(dut):
    await reset(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0

    defaults = [
        (0x00, 0), (0x04, 0), (0x08, 1), (0x0C, 0),
        (0x10, 0), (0x14, 0x60), (0x1C, 0), (0x20, 0),
        (0x24, 0), (0x28, 0x10000), (0x2C, 0),
    ]
    for addr, value in defaults:
        assert await read(dut, addr) == value

    rng = Random(923)
    for addr, mask in [(4, 7), (12, 127), (16, 16), (28, 255),
                       (32, 65535), (36, 15), (44, 193)]:
        for _ in range(12):
            value = rng.getrandbits(32)
            alias = addr | rng.randrange(4) | (rng.randrange(1, 1 << 16) << 12)
            await write(dut, alias, value)
            assert await read(dut, addr) == (value & mask)

    await write(dut, 4, 0)
    await write(dut, 12, 0)
    await write(dut, 16, 0)
    await write(dut, 32, 0)
    await write(dut, 44, 0)
    for addr in [0x18, 0x30, 0x34, 0x80, 0x3FC, 0xFFC]:
        await write(dut, addr, 0xFFFFFFFF)
        assert await read(dut, addr) == 0
    for addr in [8, 0x14, 0x28]:
        before = await peek(dut, addr)
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == before

    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x14
    await settle()
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    await settle()
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PADDR.value = 0x1C
    dut.PWDATA.value = 0x55
    await edge(dut)
    assert await read(dut, 0x1C) != 0x55

    await write(dut, 0x0C, 0x40)
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x10, 0x10)
    assert int(dut.txd_o.value) == 1
    dut.PRESETn.value = 0
    await settle()
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x0C) == 0
    assert await peek(dut, 0x10) == 0
    assert await peek(dut, 0x14) == 0x60


@cocotb.test()
async def transmit_formats_and_timing(dut):
    cases = [
        (0x00, 0x35), (0x01, 0xA6), (0x02, 0xD3), (0x03, 0xA5),
        (0x0B, 0x96), (0x1B, 0x53), (0x2B, 0x39), (0x3B, 0xC6),
        (0x04, 0x1A), (0x1F, 0xE7),
    ]
    for lcr, data in cases:
        await reset(dut)
        await write(dut, 0x0C, lcr)
        await write(dut, 0x20, 1)
        await write(dut, 0, data)
        assert int(dut.txd_o.value) == 1
        await edge(dut)
        bits = frame(data, lcr)
        assert int(dut.txd_o.value) == bits[0]
        for index in range(len(bits)):
            assert int(dut.txd_o.value) == bits[index]
            for _ in range(15):
                await edge(dut)
                assert int(dut.txd_o.value) == bits[index]
            await edge(dut)
            if index + 1 < len(bits):
                assert int(dut.txd_o.value) == bits[index + 1]
        assert int(dut.txd_o.value) == 1
        assert (await peek(dut, 0x14) & 0x60) == 0x60
        assert (await peek(dut, 0x28) & 0x40000) == 0

    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x20, 3)
    await write(dut, 0, 0xA6)
    for _ in range(8):
        await edge(dut)
        if int(dut.txd_o.value) == 0:
            break
    else:
        assert False, "transmitter did not start"
    bits = frame(0xA6, 3)
    for index, bit in enumerate(bits):
        assert int(dut.txd_o.value) == bit
        for _ in range(47):
            await edge(dut)
            assert int(dut.txd_o.value) == bit
        await edge(dut)
        if index + 1 < len(bits):
            assert int(dut.txd_o.value) == bits[index + 1]


@cocotb.test()
async def transmit_fifo_and_capture(dut):
    await reset(dut)
    await write(dut, 0x2C, 1)
    values = [0x81, 0x32, 0xE7, 0x15, 0xA9, 0x46, 0x71, 0xC3,
              0x0F, 0xF0, 0x5A, 0xA5, 0x11, 0x22, 0x44, 0x88]
    for value in values:
        await write(dut, 0, value)
    assert (await peek(dut, 0x28) >> 8) & 31 == 16
    await write(dut, 0, 0xFF)
    assert (await peek(dut, 0x28) >> 8) & 31 == 16

    await write(dut, 0x0C, 3)
    await write(dut, 0x20, 1)
    await edge(dut)
    for value in values:
        for bit in frame(value, 3):
            assert int(dut.txd_o.value) == bit
            await cycles(dut, 15)
            assert int(dut.txd_o.value) == bit
            await edge(dut)
    assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28) & 0x41F00) == 0

    await reset(dut)
    await write(dut, 0, 0x12)
    await write(dut, 0, 0xA5)
    assert (await peek(dut, 0x28) >> 8) & 31 == 1
    await write(dut, 0x0C, 3)
    await write(dut, 0x20, 1)
    await edge(dut)
    for bit in frame(0xA5, 3):
        assert int(dut.txd_o.value) == bit
        await cycles(dut, 16)

    await reset(dut)
    await write(dut, 0x0C, 0x1B)
    await write(dut, 0x20, 1)
    await write(dut, 0, 0xA6)
    await edge(dut)
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x0C, 0)
    await cycles(dut, 14)
    for bit in frame(0xA6, 0x1B)[1:]:
        assert int(dut.txd_o.value) == bit
        await cycles(dut, 16)

    await reset(dut)
    await write(dut, 0x2C, 1)
    await write(dut, 0, 0x33)
    await write(dut, 0x2C, 5)
    assert (await peek(dut, 0x28) >> 8) & 31 == 0
    assert await read(dut, 0x2C) == 1
    await write(dut, 0, 0x44)
    await write(dut, 0x2C, 0)
    assert (await peek(dut, 0x28) >> 8) & 31 == 0


@cocotb.test()
async def receive_formats_errors_and_fifo(dut):
    await reset(dut)
    await write(dut, 0x20, 1)
    cases = [
        (0x00, 0xF5, False, False),
        (0x01, 0xB6, False, False),
        (0x02, 0xE3, False, False),
        (0x03, 0xA5, False, False),
        (0x0B, 0x96, False, False),
        (0x1B, 0x53, True, False),
        (0x2B, 0x39, True, False),
        (0x3B, 0xC6, False, False),
        (0x03, 0x42, False, True),
        (0x03, 0x00, False, True),
        (0x0B, 0x00, True, True),
    ]
    for lcr, data, bad_parity, bad_stop in cases:
        await write(dut, 0x0C, lcr)
        await send_rx(dut, data, lcr, bad_parity, bad_stop)
        nbits = 5 + (lcr & 3)
        actual_data = data & ((1 << nbits) - 1)
        pe = int(bool(lcr & 8) and bad_parity)
        fe = int(bad_stop)
        pbit = parity(actual_data, nbits, lcr) ^ int(bad_parity)
        bi = int(bad_stop and actual_data == 0 and
                 (not (lcr & 8) or pbit == 0))
        expected = actual_data | (pe << 8) | (fe << 9) | (bi << 10)
        assert (await peek(dut, 0x28) & 31) == 1
        lsr = await read(dut, 0x14)
        assert lsr & 1
        assert ((lsr >> 2) & 7) == (pe | (fe << 1) | (bi << 2))
        assert await read(dut, 0) == expected
        assert await read(dut, 0) == 0
        assert (await read(dut, 0x14) & 0x1F) == 0

    await write(dut, 0x2C, 1)
    await write(dut, 0x0C, 0x1B)
    await send_rx(dut, 0x21, 0x1B)
    await send_rx(dut, 0x32, 0x1B, True)
    await send_rx(dut, 0x43, 0x1B)
    assert (await peek(dut, 0x28) & 31) == 3
    assert (await peek(dut, 0x14) & 0x84) == 0x80
    assert await read(dut, 0) == 0x21
    assert (await peek(dut, 0x14) & 0x84) == 0x84
    assert (await read(dut, 0x14) & 0x84) == 0x84
    assert (await peek(dut, 0x14) & 0x84) == 0x80
    assert await read(dut, 0) == 0x132
    assert (await peek(dut, 0x14) & 0x80) == 0
    assert await read(dut, 0) == 0x43

    for value in range(17):
        await send_rx(dut, value + 0x40, 0x1B)
    assert (await peek(dut, 0x28) & 31) == 16
    assert (await read(dut, 0x14) & 2) == 2
    assert (await peek(dut, 0x14) & 2) == 0
    for value in range(16):
        assert await read(dut, 0) == value + 0x40
    assert await read(dut, 0) == 0

    await write(dut, 0x2C, 0)
    await send_rx(dut, 0x61, 0x1B)
    await send_rx(dut, 0x72, 0x1B)
    assert (await peek(dut, 0x28) & 31) == 1
    assert (await read(dut, 0x14) & 2) == 2
    assert await read(dut, 0) == 0x72


@cocotb.test()
async def receive_filter(dut):
    await reset(dut)
    for width in range(16):
        dut.rxd_i.value = 1
        await cycles(dut, 25)
        await write(dut, 0x24, width)
        await cycles(dut, 25)
        s1 = 1
        s2 = 1
        filt = 1
        counter = 0
        pattern = []
        for length in [1, 2, 3, 5, 8, 15, 20, 1, 17]:
            pattern.extend([0] * length)
            pattern.extend([1] * (length + 2))
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0x28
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
            await edge(dut)
            expected = s2 if width == 0 else filt
            assert ((int(dut.PRDATA.value) >> 16) & 1) == expected
        dut.PSEL.value = 0

    await write(dut, 0x24, 0)
    await write(dut, 0x10, 0x10)
    await write(dut, 0x0C, 0x40)
    assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28) & 0x10000) == 0
    await write(dut, 0x0C, 0)
    assert (await peek(dut, 0x28) & 0x10000) != 0


@cocotb.test()
async def interrupts_and_timeout(dut):
    await reset(dut)
    await write(dut, 4, 2)
    assert (await peek(dut, 8) & 15) == 2
    await cycles(dut, 2)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 8) == 2
    assert (await peek(dut, 8) & 15) == 1
    await cycles(dut, 2)
    assert int(dut.IRQ.value) == 0
    await write(dut, 4, 2)
    assert (await peek(dut, 8) & 15) == 1
    await write(dut, 4, 0)
    await write(dut, 4, 2)
    assert (await peek(dut, 8) & 15) == 2
    await write(dut, 0, 0x55)
    assert (await peek(dut, 8) & 15) == 1

    await reset(dut)
    await write(dut, 0x0C, 0x1B)
    await write(dut, 0x20, 1)
    await write(dut, 0x2C, 0x41)
    await write(dut, 4, 7)
    await send_rx(dut, 0x51, 0x1B, True)
    assert (await peek(dut, 8) & 15) == 6
    assert int(dut.IRQ.value) == 1
    assert (await read(dut, 0x14) & 4) == 4
    assert (await peek(dut, 8) & 15) == 2
    await cycles(dut, 800)
    assert (await peek(dut, 0x28) & 0x80000) != 0
    assert (await peek(dut, 8) & 15) == 0xC
    assert (await read(dut, 8) & 15) == 0xC
    assert (await peek(dut, 0x28) & 0x100000) != 0
    await send_rx(dut, 0x52, 0x1B)
    await send_rx(dut, 0x53, 0x1B)
    await send_rx(dut, 0x54, 0x1B)
    assert (await peek(dut, 8) & 15) == 4
    assert (await read(dut, 8) & 15) == 4
    assert await read(dut, 0) == 0x151
    assert (await peek(dut, 8) & 15) == 2
    assert (await read(dut, 8) & 15) == 2
    await cycles(dut, 2)
    assert int(dut.IRQ.value) == 0
    await cycles(dut, 800)
    assert (await peek(dut, 8) & 15) == 0xC
    await write(dut, 0x2C, 0x43)
    assert (await peek(dut, 0x28) & 31) == 0
    assert (await peek(dut, 0x28) & 0x80000) == 0
    await cycles(dut, 2)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def loopback_and_break(dut):
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x10, 0x10)
    await write(dut, 0x20, 1)
    dut.rxd_i.value = 0
    await write(dut, 0, 0xA6)
    await cycles(dut, 200)
    assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28) & 31) == 1
    assert await read(dut, 0) == 0xA6
    await write(dut, 0x0C, 0x43)
    await cycles(dut, 200)
    assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28) & 31) == 1
    assert (await read(dut, 0) & 0x7FF) == 0x600
    await write(dut, 0x0C, 3)
    dut.rxd_i.value = 1
    await cycles(dut, 25)
