import cocotb
from cocotb.triggers import Timer
from random import Random


async def settle():
    await Timer(1, unit="ns")


async def cycle(dut, count=1):
    for unused in range(count):
        await Timer(1, unit="ns")
        dut.PCLK.value = 1
        await Timer(1, unit="ns")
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
    await cycle(dut, 3)
    dut.PRESETn.value = 1
    await settle()


async def write(dut, addr, data):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await cycle(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def peek(dut, addr, enable=0):
    dut.PSEL.value = 1
    dut.PENABLE.value = enable
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await settle()
    value = int(dut.PRDATA.value)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def read(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await settle()
    value = int(dut.PRDATA.value)
    await cycle(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


def parity(data, n, eps, stick):
    x = 0
    for bit in range(n):
        x ^= (data >> bit) & 1
    if stick:
        return 0 if eps else 1
    return x if eps else 1 - x


def frame(data, lcr):
    n = 5 + (lcr & 3)
    bits = [0]
    for bit in range(n):
        bits.append((data >> bit) & 1)
    if lcr & 8:
        bits.append(parity(data, n, (lcr >> 4) & 1, (lcr >> 5) & 1))
    bits.append(1)
    if lcr & 4:
        bits.append(1)
    return bits


async def send_rx(dut, data, lcr, bad_parity=False, bad_stop=False):
    n = 5 + (lcr & 3)
    bits = [0]
    for bit in range(n):
        bits.append((data >> bit) & 1)
    if lcr & 8:
        p = parity(data, n, (lcr >> 4) & 1, (lcr >> 5) & 1)
        bits.append(p ^ int(bad_parity))
    bits.append(0 if bad_stop else 1)
    for bit in bits:
        dut.rxd_i.value = bit
        await cycle(dut, 16)
    dut.rxd_i.value = 1
    await cycle(dut, 20)


async def check_tx_frame(dut, data, lcr, change_lcr=None):
    bits = frame(data, lcr)
    for index, bit in enumerate(bits):
        assert int(dut.txd_o.value) == bit, (index, bit, data, lcr)
        for tick in range(16):
            if change_lcr is not None and index == 1 and tick == 3:
                dut.PSEL.value = 1
                dut.PENABLE.value = 1
                dut.PWRITE.value = 1
                dut.PADDR.value = 0x0C
                dut.PWDATA.value = change_lcr
            await cycle(dut)
            dut.PSEL.value = 0
            dut.PENABLE.value = 0
            dut.PWRITE.value = 0
            if tick != 15:
                assert int(dut.txd_o.value) == bit, (index, tick, data, lcr)


@cocotb.test()
async def registers_and_reset(dut):
    await reset(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0

    defaults = {
        0x00: 0, 0x04: 0, 0x08: 1, 0x0C: 0, 0x10: 0,
        0x14: 0x60, 0x18: 0, 0x1C: 0, 0x20: 0, 0x24: 0,
        0x28: 0x10000, 0x2C: 0, 0x30: 0, 0xFFC: 0,
    }
    for addr in defaults:
        assert await peek(dut, addr) == defaults[addr], addr
        assert await peek(dut, addr, 1) == defaults[addr], addr

    for addr, mask in [(4, 7), (12, 0x7F), (16, 0x10),
                       (28, 0xFF), (32, 0xFFFF), (36, 0xF),
                       (44, 0xC1)]:
        await write(dut, addr, 0xFFFFFFFF)
        print("AUDIT tf2 after write", hex(addr), "FSR =", hex(await peek(dut, 0x28)))
        assert await peek(dut, addr) == mask, addr
        await write(dut, addr, 0)
        assert await peek(dut, addr) == 0, addr

    await write(dut, 0x1C, 0xA5)
    for addr in [0x1C, 0x1D, 0x1E, 0x1F, 0x1234501C, 0xFFFFF01F]:
        assert await peek(dut, addr) == 0xA5
    await write(dut, 0xABCD001F, 0x36)
    assert await peek(dut, 0x1C) == 0x36

    for addr in [0x18, 0x30, 0x34, 0x100, 0xFFC]:
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0

    await write(dut, 8, 0)
    await write(dut, 0x14, 0)
    await write(dut, 0x28, 0)
    assert await peek(dut, 8) == 1
    assert await peek(dut, 0x14) == 0x60
    assert await peek(dut, 0x28) == 0x110000

    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x1C
    dut.PWDATA.value = 0xFF
    await cycle(dut)
    assert await peek(dut, 0x1C) == 0x36
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x1C
    dut.PWDATA.value = 0xFF
    await settle()
    assert int(dut.PRDATA.value) == 0
    await cycle(dut)
    assert await peek(dut, 0x1C) == 0x36

    await write(dut, 0x0C, 0x40)
    await settle()
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x10, 0x10)
    await settle()
    assert int(dut.txd_o.value) == 1
    await write(dut, 0x10, 0)
    await settle()
    assert int(dut.txd_o.value) == 0

    # Reset is asynchronous: no clock edge occurs between assertion and checks.
    dut.PRESETn.value = 0
    await settle()
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x0C) == 0
    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0x14) == 0x60
    assert await peek(dut, 0x28) == 0x10000


@cocotb.test()
async def transmit_formats_and_fifo(dut):
    await reset(dut)
    await write(dut, 0x20, 1)
    cases = [
        (0x00, 0xB5), (0x01, 0x96), (0x02, 0xD3), (0x03, 0xA5),
        (0x0B, 0x53), (0x1B, 0xA6), (0x2B, 0x37), (0x3B, 0xC9),
        (0x0C, 0xE2), (0x1E, 0x6D), (0x37, 0x81),
    ]
    for lcr, data in cases:
        await write(dut, 0x0C, lcr)
        await write(dut, 0x00, data)
        assert int(dut.txd_o.value) == 1
        await cycle(dut)
        assert int(dut.txd_o.value) == 0
        await check_tx_frame(dut, data, lcr)
        assert int(dut.txd_o.value) == 1
        assert (await peek(dut, 0x28) & (1 << 18)) == 0

    # The format is captured at load, not re-read during a frame.
    await write(dut, 0x0C, 0x1B)
    await write(dut, 0, 0xA7)
    await cycle(dut)
    await check_tx_frame(dut, 0xA7, 0x1B, change_lcr=0x04)
    await write(dut, 0, 0xD5)
    await cycle(dut)
    await check_tx_frame(dut, 0xD5, 0x04)

    # With the clock stopped, fill the FIFO and verify full writes are discarded.
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 1)
    values = [(i * 37 + 11) & 255 for i in range(18)]
    for value in values:
        await write(dut, 0, value)
    assert (await peek(dut, 0x28) >> 8) & 31 == 16
    assert (await peek(dut, 0x14) & 0x60) == 0
    await write(dut, 0x20, 1)
    await cycle(dut)
    for value in values[:16]:
        await check_tx_frame(dut, value, 3)
    assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28) & 0x41F00) == 0
    assert (await peek(dut, 0x14) & 0x60) == 0x60

    # In non-FIFO mode a full holding register is replaced.
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0, 0x12)
    await write(dut, 0, 0xE4)
    assert (await peek(dut, 0x28) >> 8) & 31 == 1
    await write(dut, 0x20, 1)
    await cycle(dut)
    await check_tx_frame(dut, 0xE4, 3)

    await reset(dut)
    await write(dut, 0x2C, 1)
    await write(dut, 0, 0x11)
    await write(dut, 0, 0x22)
    await write(dut, 0x2C, 5)
    assert (await peek(dut, 0x28) >> 8) & 31 == 0
    assert await peek(dut, 0x2C) == 1
    await write(dut, 0, 0x33)
    await write(dut, 0x2C, 0)
    assert (await peek(dut, 0x28) >> 8) & 31 == 0


@cocotb.test()
async def receive_flags_fifo_and_overrun(dut):
    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x0C, 0x1B)
    await write(dut, 0x2C, 1)

    await send_rx(dut, 0x52, 0x1B)
    await send_rx(dut, 0xA3, 0x1B, bad_parity=True)
    await send_rx(dut, 0x35, 0x1B, bad_stop=True)
    await send_rx(dut, 0x00, 0x1B, bad_stop=True)
    assert (await peek(dut, 0x28) & 31) == 4
    assert (await peek(dut, 0x14) & 0x9F) == 0x81

    assert await read(dut, 0) == 0x52
    assert (await peek(dut, 0x14) & 0x9F) == 0x85
    assert (await read(dut, 0x14) & 0x9F) == 0x85
    assert (await peek(dut, 0x14) & 0x9F) == 0x81
    assert await read(dut, 0) == 0x1A3
    assert (await peek(dut, 0x14) & 0x9F) == 0x89
    await read(dut, 0x14)
    assert await read(dut, 0) == 0x235
    assert (await peek(dut, 0x14) & 0x9F) == 0x99
    await read(dut, 0x14)
    assert await read(dut, 0) == 0x600
    assert (await peek(dut, 0x14) & 0x81) == 0
    assert await read(dut, 0) == 0

    # Full FIFO drops the newest character and sets OE.
    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 1)
    for value in range(17):
        await send_rx(dut, value + 0x40, 3)
    assert (await peek(dut, 0x28) & 31) == 16
    assert (await peek(dut, 0x14) & 3) == 3
    await write(dut, 0x14, 0)
    assert (await peek(dut, 0x14) & 2) == 2
    assert (await read(dut, 0x14) & 2) == 2
    assert (await peek(dut, 0x14) & 2) == 0
    for value in range(16):
        assert await read(dut, 0) == value + 0x40
    assert await read(dut, 0) == 0

    # Non-FIFO overrun replaces the old entry.
    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x0C, 3)
    await send_rx(dut, 0x91, 3)
    await send_rx(dut, 0x6E, 3)
    assert (await peek(dut, 0x28) & 31) == 1
    assert (await peek(dut, 0x14) & 3) == 3
    assert await read(dut, 0) == 0x6E

    # Word lengths and parity modes on the receive side.
    for lcr, data in [(0, 0xF5), (1, 0xD2), (2, 0xEC),
                      (0x0B, 0x69), (0x2A, 0xC7), (0x39, 0xB5)]:
        await write(dut, 0x0C, lcr)
        await send_rx(dut, data, lcr)
        assert await read(dut, 0) == (data & ((1 << (5 + (lcr & 3))) - 1))


@cocotb.test()
async def interrupts_and_timeout(dut):
    await reset(dut)
    await write(dut, 4, 2)
    assert await peek(dut, 8) == 2
    assert (await peek(dut, 0x28) & (1 << 20)) != 0
    assert int(dut.IRQ.value) == 0
    assert await read(dut, 8) == 2
    assert int(dut.IRQ.value) == 1
    assert await peek(dut, 8) == 1
    await cycle(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0, 0x55)
    assert (await peek(dut, 0x28) & (1 << 20)) == 0
    await write(dut, 0x20, 1)
    await cycle(dut)
    # The FIFO has just become empty; the latch sees that on the next edge.
    assert (await peek(dut, 0x28) & (1 << 20)) == 0
    await cycle(dut)
    assert await peek(dut, 8) == 2
    await read(dut, 8)

    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 0x41)
    await write(dut, 4, 7)
    assert (await peek(dut, 8) & 15) == 2
    await send_rx(dut, 0x21, 3)
    # Below the four-entry trigger, THR empty initially has priority over no RX.
    assert (await peek(dut, 8) & 15) == 2
    assert (await read(dut, 8) & 15) == 2
    assert (await peek(dut, 8) & 15) == 1
    await cycle(dut, 650)
    assert (await peek(dut, 0x28) & (1 << 19)) != 0
    assert (await peek(dut, 8) & 15) == 0xC
    await cycle(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0) == 0x21
    assert (await peek(dut, 0x28) & (1 << 19)) == 0

    for value in [0x30, 0x31, 0x32]:
        await send_rx(dut, value, 3)
    assert (await peek(dut, 8) & 15) == 1
    await send_rx(dut, 0x33, 3)
    assert (await peek(dut, 8) & 15) == 4
    assert (await read(dut, 8) & 15) == 4
    assert (await peek(dut, 8) & 15) == 4
    assert await read(dut, 0) == 0x30
    assert (await peek(dut, 8) & 15) == 1

    # A line-status interrupt has priority over data available.
    await write(dut, 0x2C, 3)
    await send_rx(dut, 0x55, 3, bad_stop=True)
    assert (await peek(dut, 8) & 15) == 6
    assert (await read(dut, 8) & 15) == 6
    assert (await peek(dut, 8) & 15) == 6
    assert (await read(dut, 0x14) & 8) != 0
    assert (await peek(dut, 8) & 15) == 4


@cocotb.test()
async def receive_filter_and_loopback(dut):
    await reset(dut)
    rng = Random(24518)
    s1 = 1
    s2 = 1
    filt = 1
    counter = 0
    width = 0
    pin = 1

    # Reference the synchronizer and filter on every edge, including width
    # changes and pulses shorter than the programmed width.
    for index in range(500):
        if index % 7 == 0 or rng.randrange(9) == 0:
            pin = rng.randrange(2)
        new_width = width
        do_write = index % 37 == 0
        if do_write:
            new_width = rng.randrange(16)
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = 1
            dut.PADDR.value = 0x24
            dut.PWDATA.value = new_width
        else:
            dut.PSEL.value = 0
            dut.PENABLE.value = 0
            dut.PWRITE.value = 0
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
        width = new_width
        await cycle(dut)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        expected = s2 if width == 0 else filt
        actual = (await peek(dut, 0x28) >> 16) & 1
        assert actual == expected, (index, width, pin, actual, expected)

    # Loopback uses internal TXS, while the external transmit pin stays high.
    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x0C, 3)
    await write(dut, 0x10, 0x10)
    dut.rxd_i.value = 0
    await write(dut, 0, 0xA6)
    for unused in range(180):
        await cycle(dut)
        assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28) & 31) == 1
    assert await read(dut, 0) == 0xA6
