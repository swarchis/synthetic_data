from cocotb import test
from cocotb.triggers import Timer
from random import Random


async def settle():
    await Timer(1, unit="ns")


async def step(dut, count=1):
    for _ in range(count):
        await Timer(5, unit="ns")
        dut.PCLK.value = 1
        await Timer(5, unit="ns")
        dut.PCLK.value = 0
        await Timer(1, unit="ns")


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    await step(dut, 3)
    dut.PRESETn.value = 1
    await settle()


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
    await settle()


async def read(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await settle()
    setup_value = int(dut.PRDATA.value)
    await step(dut)
    dut.PENABLE.value = 1
    await settle()
    value = int(dut.PRDATA.value)
    assert value == setup_value, "read value changed between setup and access"
    await step(dut)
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
    return int(dut.PRDATA.value)


def parity(data, n, eps, stick):
    x = 0
    for i in range(n):
        x ^= (data >> i) & 1
    if stick:
        return 0 if eps else 1
    return x if eps else 1 - x


async def send_char(dut, data, lcr, bad_parity=False, bad_stop=False,
                    pulse=False):
    n = 5 + (lcr & 3)
    bits = [0]
    for i in range(n):
        bits.append((data >> i) & 1)
    if lcr & 8:
        p = parity(data, n, bool(lcr & 16), bool(lcr & 32))
        bits.append(p ^ int(bad_parity))
    bits.append(0 if bad_stop else 1)
    for index, bit in enumerate(bits):
        dut.rxd_i.value = bit
        if pulse and 1 <= index <= n:
            await step(dut, 8)
            dut.rxd_i.value = 1 - bit
            await step(dut)
            dut.rxd_i.value = bit
            await step(dut, 7)
        else:
            await step(dut, 16)
    dut.rxd_i.value = 1
    await step(dut, 12)


@test()
async def registers_and_apb(dut):
    await reset(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    defaults = {
        0x00: 0, 0x04: 0, 0x08: 1, 0x0c: 0, 0x10: 0,
        0x14: 0x60, 0x18: 0, 0x1c: 0, 0x20: 0, 0x24: 0,
        0x28: 0x10000, 0x2c: 0, 0x30: 0, 0xffc: 0,
    }
    for addr, value in defaults.items():
        assert await read(dut, addr) == value

    rng = Random(719)
    masks = {0x04: 7, 0x0c: 0x7f, 0x10: 0x10,
             0x1c: 0xff, 0x20: 0xffff, 0x24: 0xf,
             0x2c: 0xc1}
    for addr, mask in masks.items():
        for value in [0, 0xffffffff, 0xaaaaaaaa, 0x55555555,
                      rng.getrandbits(32), rng.getrandbits(32)]:
            await write(dut, addr, value)
            assert await read(dut, addr) == (value & mask), hex(addr)
            alias = 0xa5b00000 | addr | 3
            assert await read(dut, alias) == (value & mask), hex(alias)

    await write(dut, 0x1c, 0x53)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x1c
    dut.PWDATA.value = 0xa7
    await step(dut, 3)
    assert await read(dut, 0x1c) == 0x53

    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x1c
    dut.PWDATA.value = 0x9a
    await step(dut, 2)
    dut.PSEL.value = 0
    await settle()
    assert await read(dut, 0x1c) == 0x53

    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    await settle()
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    await settle()
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1
    dut.PSEL.value = 0

    await write(dut, 0x18, 0xffffffff)
    await write(dut, 0xffc, 0xffffffff)
    assert await read(dut, 0x18) == 0
    assert await read(dut, 0xffc) == 0
    await write(dut, 0x08, 0xffffffff)
    await write(dut, 0x14, 0xffffffff)
    await write(dut, 0x28, 0xffffffff)

    print("AUDIT tf7 MCR before break =", hex(await peek(dut, 0x10)))
    await write(dut, 0x10, 0)
    await write(dut, 0x0c, 0x40)
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x10, 0x10)
    assert int(dut.txd_o.value) == 1
    await write(dut, 0x10, 0)
    assert int(dut.txd_o.value) == 0

    dut.PRESETn.value = 0
    await settle()
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x14) == 0x60
    assert await peek(dut, 0x1c) == 0
    assert await peek(dut, 0x28) == 0x10000


@test()
async def fifo_control_and_thr_interrupt(dut):
    await reset(dut)
    await write(dut, 0x04, 2)
    fsr = await peek(dut, 0x28)
    assert fsr & (1 << 20)
    await step(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x08) == 2
    assert not (await peek(dut, 0x28) & (1 << 20))
    await step(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x00, 0x12)
    assert (await peek(dut, 0x28) >> 8) & 31 == 1
    assert await peek(dut, 0x14) == 0
    await write(dut, 0x00, 0x34)
    assert (await peek(dut, 0x28) >> 8) & 31 == 1

    await write(dut, 0x2c, 1)
    assert (await peek(dut, 0x28) >> 8) & 31 == 0
    await step(dut)
    assert await peek(dut, 0x28) & (1 << 20)
    assert await read(dut, 0x08) == 0xc2

    for i in range(18):
        await write(dut, 0x00, i)
    assert (await peek(dut, 0x28) >> 8) & 31 == 16
    assert not (await peek(dut, 0x28) & (1 << 20))
    await write(dut, 0x2c, 0xc5)
    assert await read(dut, 0x2c) == 0xc1
    assert (await peek(dut, 0x28) >> 8) & 31 == 0
    await step(dut)
    assert await peek(dut, 0x28) & (1 << 20)

    await write(dut, 0x00, 0x55)
    await write(dut, 0x2c, 0xc0)
    assert (await peek(dut, 0x28) >> 8) & 31 == 0
    assert await read(dut, 0x2c) == 0xc0


@test()
async def transmit_waveforms(dut):
    cases = [
        (0x00, 0xe5, 0x1a),
        (0x07, 0x96, 0x69),
        (0x0b, 0x35, 0xa6),
        (0x1a, 0xd3, 0x5a),
        (0x29, 0x77, 0x24),
        (0x3f, 0xa5, 0x3c),
    ]
    for lcr, first, second in cases:
        await reset(dut)
        await write(dut, 0x0c, lcr)
        await write(dut, 0x2c, 1)
        await write(dut, 0x00, first)
        await write(dut, 0x00, second)
        assert (await peek(dut, 0x28) >> 8) & 31 == 2
        await write(dut, 0x20, 1)
        await step(dut)
        assert int(dut.txd_o.value) == 0
        fsr = await peek(dut, 0x28)
        assert (fsr >> 8) & 31 == 1
        assert fsr & (1 << 18)

        n = 5 + (lcr & 3)
        waveform = []
        for data in [first, second]:
            waveform.append(0)
            for i in range(n):
                waveform.append((data >> i) & 1)
            if lcr & 8:
                waveform.append(parity(data, n, bool(lcr & 16),
                                       bool(lcr & 32)))
            waveform.extend([1] * (2 if lcr & 4 else 1))
        for bit in waveform:
            for _ in range(16):
                assert int(dut.txd_o.value) == bit, (lcr, bit)
                await step(dut)
        assert int(dut.txd_o.value) == 1
        fsr = await peek(dut, 0x28)
        assert not (fsr & (1 << 18))
        assert ((fsr >> 8) & 31) == 0
        assert (await peek(dut, 0x14) & 0x60) == 0x60


@test()
async def receive_formats_and_errors(dut):
    cases = [
        (0x00, 0xff), (0x01, 0x25), (0x02, 0xd3), (0x03, 0xa6),
        (0x0b, 0x53), (0x1b, 0x96), (0x2a, 0x6d), (0x38, 0x15),
        (0x1f, 0x87),
    ]
    for lcr, data in cases:
        await reset(dut)
        await write(dut, 0x0c, lcr)
        await write(dut, 0x20, 1)
        await send_char(dut, data, lcr, pulse=True)
        assert (await peek(dut, 0x28) & 31) == 1
        assert (await peek(dut, 0x14) & 0x9f) == 1
        assert await read(dut, 0x00) == (data & ((1 << (5 + (lcr & 3))) - 1))
        assert (await peek(dut, 0x28) & 31) == 0
        assert await read(dut, 0x00) == 0

    await reset(dut)
    lcr = 0x1b
    await write(dut, 0x0c, lcr)
    await write(dut, 0x2c, 1)
    await write(dut, 0x20, 1)
    await send_char(dut, 0x37, lcr)
    await send_char(dut, 0x52, lcr, bad_parity=True)
    await send_char(dut, 0x45, lcr, bad_stop=True)
    await send_char(dut, 0x00, lcr, bad_stop=True)
    assert (await peek(dut, 0x28) & 31) == 4
    assert (await peek(dut, 0x14) & 0x9f) == 0x81
    assert await read(dut, 0x00) == 0x37
    assert (await read(dut, 0x14) & 0x9f) == 0x85
    assert (await peek(dut, 0x14) & 0x1e) == 0
    assert await read(dut, 0x00) == 0x152
    assert (await read(dut, 0x14) & 0x9f) == 0x89
    assert await read(dut, 0x00) == 0x245
    assert (await read(dut, 0x14) & 0x9f) == 0x99
    assert await read(dut, 0x00) == 0x600
    assert (await peek(dut, 0x14) & 0x9f) == 0


@test()
async def receive_overrun_and_interrupt_priority(dut):
    await reset(dut)
    await write(dut, 0x0c, 3)
    await write(dut, 0x20, 1)
    await send_char(dut, 0x12, 3)
    await send_char(dut, 0xa5, 3)
    assert (await peek(dut, 0x28) & 31) == 1
    assert (await peek(dut, 0x14) & 3) == 3
    assert await read(dut, 0x00) == 0xa5
    assert (await read(dut, 0x14) & 3) == 2
    assert (await peek(dut, 0x14) & 0x1e) == 0

    await reset(dut)
    await write(dut, 0x0c, 3)
    await write(dut, 0x2c, 0x41)
    await write(dut, 0x04, 7)
    await write(dut, 0x20, 1)
    for i in range(3):
        await send_char(dut, 0x30 + i, 3)
    assert (await peek(dut, 0x08) & 15) == 2
    await send_char(dut, 0x33, 3)
    assert (await peek(dut, 0x08) & 15) == 4
    assert await read(dut, 0x08) == 0xc4
    assert await peek(dut, 0x28) & (1 << 20)
    for i in range(4, 16):
        await send_char(dut, 0x30 + i, 3)
    await send_char(dut, 0xee, 3)
    assert (await peek(dut, 0x28) & 31) == 16
    assert (await peek(dut, 0x08) & 15) == 6
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x14, 0xffffffff)
    assert (await peek(dut, 0x08) & 15) == 6
    assert (await read(dut, 0x14) & 2) == 2
    assert (await peek(dut, 0x08) & 15) == 4
    for i in range(16):
        assert await read(dut, 0x00) == 0x30 + i
    assert (await peek(dut, 0x28) & 31) == 0
    assert (await peek(dut, 0x08) & 15) == 2


@test()
async def timeout_boundary(dut):
    await reset(dut)
    await write(dut, 0x0c, 3)
    await write(dut, 0x2c, 0x41)
    await write(dut, 0x04, 1)
    await write(dut, 0x20, 1)
    await peek(dut, 0x28)
    bits = [0]
    for i in range(8):
        bits.append((0x5a >> i) & 1)
    for bit in bits:
        dut.rxd_i.value = bit
        await step(dut, 16)
    dut.rxd_i.value = 1
    found = False
    for _ in range(20):
        await step(dut)
        if int(dut.PRDATA.value) & 31:
            found = True
            break
    assert found
    assert not (int(dut.PRDATA.value) & (1 << 19))
    limit = 64 * (7 + 3)
    await step(dut, limit - 1)
    assert not (int(dut.PRDATA.value) & (1 << 19))
    await step(dut)
    assert int(dut.PRDATA.value) & (1 << 19)
    assert (await peek(dut, 0x08) & 15) == 0xc
    await step(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x08) == 0xcc
    assert await peek(dut, 0x28) & (1 << 19)
    await write(dut, 0x2c, 1)
    assert (await peek(dut, 0x08) & 15) == 4
    assert await read(dut, 0x00) == 0x5a
    assert not (await peek(dut, 0x28) & (1 << 19))
    await step(dut)
    assert int(dut.IRQ.value) == 0


@test()
async def input_filter_and_loopback(dut):
    await reset(dut)
    rng = Random(9182)
    for width in [0, 1, 2, 3, 7, 15]:
        dut.rxd_i.value = 1
        await step(dut, 25)
        await write(dut, 0x24, width)
        await step(dut, 20)
        await peek(dut, 0x28)
        s1 = 1
        s2 = 1
        filt = 1
        counter = 0
        pin = 1
        for i in range(250):
            if i % 19 == 0 or rng.randrange(5) == 0:
                pin ^= 1
            dut.rxd_i.value = pin
            d = s2
            if width == 0:
                filt = d
                counter = 0
            elif d == filt:
                counter = 0
            elif counter + 1 >= width:
                filt = d
                counter = 0
            else:
                counter += 1
            s2 = s1
            s1 = pin
            await step(dut)
            expected = s2 if width == 0 else filt
            actual = (int(dut.PRDATA.value) >> 16) & 1
            assert actual == expected, (width, i, actual, expected)

    await reset(dut)
    await write(dut, 0x0c, 3)
    await write(dut, 0x10, 0x10)
    await write(dut, 0x20, 1)
    dut.rxd_i.value = 0
    await write(dut, 0x00, 0xa6)
    await step(dut, 200)
    assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28) & 31) == 1
    assert await read(dut, 0x00) == 0xa6
