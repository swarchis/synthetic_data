import cocotb
from cocotb.triggers import Timer


async def settle():
    await Timer(1, unit="ns")


async def cycles(dut, count=1):
    for _ in range(count):
        dut.PCLK.value = 0
        await Timer(4, unit="ns")
        dut.PCLK.value = 1
        await Timer(4, unit="ns")
        dut.PCLK.value = 0
        await Timer(2, unit="ns")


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
    await cycles(dut, 2)
    dut.PRESETn.value = 1
    await settle()


async def write(dut, addr, data):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await cycles(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await settle()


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


async def read(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await settle()
    value = int(dut.PRDATA.value)
    await cycles(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    await settle()
    return value


def parity_bit(data, n, eps, stick):
    x = 0
    for bit in range(n):
        x ^= (data >> bit) & 1
    if stick:
        return 0 if eps else 1
    return x if eps else 1 - x


async def send_rx(dut, data, lcr, bad_parity=False, bad_stop=False):
    n = 5 + (lcr & 3)
    bits = [0]
    for bit in range(n):
        bits.append((data >> bit) & 1)
    if lcr & 8:
        p = parity_bit(data, n, bool(lcr & 16), bool(lcr & 32))
        bits.append(p ^ int(bad_parity))
    bits.append(0 if bad_stop else 1)
    for bit in bits:
        dut.rxd_i.value = bit
        await cycles(dut, 16)
    dut.rxd_i.value = 1
    await cycles(dut, 20)


def tx_bits(data, lcr):
    n = 5 + (lcr & 3)
    bits = [0]
    for bit in range(n):
        bits.append((data >> bit) & 1)
    if lcr & 8:
        bits.append(parity_bit(data, n, bool(lcr & 16), bool(lcr & 32)))
    bits.append(1)
    if lcr & 4:
        bits.append(1)
    return bits


async def check_tx_stream(dut, entries, lcr):
    expected = []
    for entry in entries:
        expected.extend(tx_bits(entry, lcr))

    # DIV was zero before the write to 1, so this is the first tick.
    await cycles(dut)
    for bit in expected:
        assert int(dut.txd_o.value) == bit
        for tick in range(16):
            await cycles(dut)
            if tick < 15:
                assert int(dut.txd_o.value) == bit
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def registers_and_apb(dut):
    await reset(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    for addr, value in [
        (0x00, 0), (0x04, 0), (0x08, 1), (0x0C, 0),
        (0x10, 0), (0x14, 0x60), (0x1C, 0), (0x20, 0),
        (0x24, 0), (0x28, 0x10000), (0x2C, 0),
        (0x18, 0), (0x30, 0), (0xFFC, 0),
    ]:
        assert await peek(dut, addr) == value

    for addr, mask in [
        (0x04, 0x7), (0x0C, 0x7F), (0x10, 0x10),
        (0x1C, 0xFF), (0x20, 0xFFFF), (0x24, 0xF),
        (0x2C, 0xC1),
    ]:
        await write(dut, addr, 0xFFFFFFFF)
        print("AUDIT tp3 after write", hex(addr), "FSR =", hex(await peek(dut, 0x28)))
        assert await peek(dut, addr) == mask
        await write(dut, addr, 0)
        assert await peek(dut, addr) == 0

    await write(dut, 0x1C, 0xA5)
    for alias in [0x1C, 0x1D, 0x1E, 0x1F, 0x1234501C]:
        assert await peek(dut, alias) == 0xA5
    await write(dut, 0xFFFFF01F, 0x3C)
    assert await peek(dut, 0x1C) == 0x3C

    for addr in [0x18, 0x30, 0x34, 0x100, 0x7FC, 0xFFC]:
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0
    await write(dut, 0x08, 0xFFFFFFFF)
    await write(dut, 0x14, 0xFFFFFFFF)
    await write(dut, 0x28, 0xFFFFFFFF)
    assert await peek(dut, 0x08) == 1
    assert await peek(dut, 0x14) == 0x60
    assert await peek(dut, 0x28) == 0x110000

    # Setup cycles do not write, and PRDATA does not depend on PENABLE.
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x1C
    dut.PWDATA.value = 0x55
    await cycles(dut)
    dut.PWRITE.value = 0
    await settle()
    assert int(dut.PRDATA.value) == 0x3C
    dut.PENABLE.value = 1
    await settle()
    assert int(dut.PRDATA.value) == 0x3C
    dut.PSEL.value = 0
    await settle()
    assert int(dut.PRDATA.value) == 0
    await cycles(dut)
    assert await peek(dut, 0x1C) == 0x3C

    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    await settle()
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1
    dut.PSEL.value = 0

    # Reset assertion is asynchronous.
    dut.PRESETn.value = 0
    await settle()
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0x14) == 0x60


@cocotb.test()
async def transmitter_formats_and_fifo(dut):
    formats = [0x00, 0x03, 0x06, 0x0B, 0x1A, 0x29, 0x3F]
    for lcr in formats:
        await reset(dut)
        await write(dut, 0x0C, lcr)
        await write(dut, 0x2C, 1)
        entries = [0xA5, 0x3C]
        for entry in entries:
            await write(dut, 0x00, entry)
        assert ((await peek(dut, 0x28)) >> 8) & 31 == 2
        assert (await peek(dut, 0x14)) & 0x60 == 0
        await write(dut, 0x20, 1)
        await check_tx_stream(dut, entries, lcr)
        assert ((await peek(dut, 0x28)) >> 8) & 31 == 0
        assert (await peek(dut, 0x14)) & 0x60 == 0x60

    # A full FIFO discards additional writes.
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 1)
    entries = [((i * 37) + 11) & 255 for i in range(16)]
    for entry in entries:
        await write(dut, 0x00, entry)
    await write(dut, 0x00, 0xEE)
    assert ((await peek(dut, 0x28)) >> 8) & 31 == 16
    await write(dut, 0x20, 1)
    await check_tx_stream(dut, entries, 3)

    # With FIFOs disabled, a full holding register is replaced.
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x00, 0x12)
    await write(dut, 0x00, 0xD3)
    assert ((await peek(dut, 0x28)) >> 8) & 31 == 1
    await write(dut, 0x20, 1)
    await check_tx_stream(dut, [0xD3], 3)

    # Break and loopback affect the pin combinationally.
    await reset(dut)
    await write(dut, 0x0C, 0x40)
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x10, 0x10)
    assert int(dut.txd_o.value) == 1
    assert ((await peek(dut, 0x28)) >> 16) & 1 == 0
    await write(dut, 0x0C, 0)
    assert int(dut.txd_o.value) == 1
    assert ((await peek(dut, 0x28)) >> 16) & 1 == 1


@cocotb.test()
async def receive_formats_and_errors(dut):
    for lcr in [0x00, 0x01, 0x02, 0x03, 0x0B, 0x1A, 0x29, 0x38, 0x3F]:
        await reset(dut)
        await write(dut, 0x0C, lcr)
        await write(dut, 0x2C, 1)
        await write(dut, 0x20, 1)
        data = 0xD5
        await send_rx(dut, data, lcr)
        mask = (1 << (5 + (lcr & 3))) - 1
        assert (await peek(dut, 0x28)) & 31 == 1
        assert await peek(dut, 0x00) == (data & mask)
        assert (await peek(dut, 0x14)) & 0x9F == 1
        assert await read(dut, 0x00) == (data & mask)
        assert await read(dut, 0x00) == 0

    await reset(dut)
    lcr = 0x1B
    await write(dut, 0x0C, lcr)
    await write(dut, 0x2C, 1)
    await write(dut, 0x20, 1)
    await send_rx(dut, 0x53, lcr)
    await send_rx(dut, 0xA6, lcr, bad_parity=True)
    await send_rx(dut, 0x39, lcr, bad_stop=True)
    assert (await peek(dut, 0x28)) & 31 == 3
    assert (await peek(dut, 0x14)) & 0x9F == 0x81
    assert await read(dut, 0x00) == 0x53
    assert (await peek(dut, 0x14)) & 0x9F == 0x85
    # A write to LSR has no clearing effect.
    await write(dut, 0x14, 0xFFFFFFFF)
    assert (await read(dut, 0x14)) & 0x9F == 0x85
    assert (await peek(dut, 0x14)) & 0x9F == 0x81
    assert await read(dut, 0x00) == 0x1A6
    assert (await peek(dut, 0x14)) & 0x9F == 0x89
    assert await read(dut, 0x00) == 0x239
    # Sticky FE remains after the entry is removed; RFE does not.
    assert (await peek(dut, 0x14)) & 0x9F == 0x08
    await read(dut, 0x14)
    assert (await peek(dut, 0x14)) & 0x9F == 0

    # All-zero data, zero parity and a bad stop produce break.
    await send_rx(dut, 0, lcr, bad_stop=True)
    assert await peek(dut, 0x00) == 0x600
    assert (await peek(dut, 0x14)) & 0x9F == 0x99
    assert await read(dut, 0x00) == 0x600
    await read(dut, 0x14)


@cocotb.test()
async def receive_fifo_overrun_and_clear(dut):
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x20, 1)

    # Non-FIFO overrun replaces the old entry.
    await send_rx(dut, 0x12, 3)
    await send_rx(dut, 0x34, 3)
    assert (await peek(dut, 0x28)) & 31 == 1
    assert (await peek(dut, 0x14)) & 3 == 3
    assert await read(dut, 0x00) == 0x34
    assert (await read(dut, 0x14)) & 2 == 2
    assert (await peek(dut, 0x14)) & 2 == 0

    await write(dut, 0x2C, 1)
    entries = [((i * 19) + 7) & 255 for i in range(16)]
    for entry in entries:
        await send_rx(dut, entry, 3)
    assert (await peek(dut, 0x28)) & 31 == 16
    await send_rx(dut, 0xEF, 3)
    assert (await peek(dut, 0x28)) & 31 == 16
    assert (await peek(dut, 0x14)) & 2 == 2
    for entry in entries:
        assert await read(dut, 0x00) == entry
    assert await read(dut, 0x00) == 0
    assert (await read(dut, 0x14)) & 2 == 2

    await send_rx(dut, 0x11, 3)
    await write(dut, 0x2C, 0xC3)
    assert await peek(dut, 0x2C) == 0xC1
    assert (await peek(dut, 0x28)) & 31 == 0
    await send_rx(dut, 0x22, 3)
    await write(dut, 0x2C, 0xC0)
    assert (await peek(dut, 0x28)) & 31 == 0
    assert await peek(dut, 0x2C) == 0xC0


@cocotb.test()
async def interrupts_and_timeout(dut):
    await reset(dut)
    await write(dut, 0x04, 2)
    assert (await peek(dut, 0x28)) & (1 << 20)
    assert await peek(dut, 0x08) == 2
    await cycles(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x08) == 2
    assert (await peek(dut, 0x28)) & (1 << 20) == 0
    assert await peek(dut, 0x08) == 1
    await cycles(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 0xC1)
    await write(dut, 0x20, 1)
    await write(dut, 0x04, 7)
    await send_rx(dut, 0x45, 3)
    assert (await peek(dut, 0x08)) & 15 == 1
    await cycles(dut, 700)
    assert (await peek(dut, 0x28)) & (1 << 19)
    assert (await peek(dut, 0x08)) & 15 == 12
    await cycles(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x00) == 0x45
    assert (await peek(dut, 0x28)) & (1 << 19) == 0
    await cycles(dut)
    assert int(dut.IRQ.value) == 0

    # Trigger levels and line-status priority.
    for i in range(14):
        await send_rx(dut, i + 1, 3)
        level = i + 1
        iid = (await peek(dut, 0x08)) & 15
        if level >= 14:
            assert iid == 4
    await write(dut, 0x2C, 0x81)
    assert (await peek(dut, 0x08)) & 15 == 4
    await write(dut, 0x2C, 0x41)
    assert (await peek(dut, 0x08)) & 15 == 4
    await write(dut, 0x2C, 0x01)
    assert (await peek(dut, 0x08)) & 15 == 4
    await send_rx(dut, 0x77, 3, bad_stop=True)
    # The bad entry is behind clean entries, so FE becomes sticky only
    # when that entry reaches the head.
    assert (await peek(dut, 0x08)) & 15 == 4
    for i in range(14):
        assert await read(dut, 0x00) == i + 1
    assert (await peek(dut, 0x08)) & 15 == 6
    assert (await read(dut, 0x14)) & 8
    assert (await peek(dut, 0x08)) & 15 == 4
    assert await read(dut, 0x00) == 0x277


@cocotb.test()
async def receive_filter(dut):
    # Model the two synchronizer stages and filter at each edge.
    for width in [0, 1, 2, 3, 7, 15]:
        await reset(dut)
        await write(dut, 0x24, width)
        s1 = 1
        s2 = 1
        filt = 1
        counter = 0
        pattern = (
            [0, 1] * 5
            + [0] * 4 + [1] * 3
            + [0] * 20 + [1] * 20
            + [0] * 2 + [1] * 18
            + [0] * 16 + [1] * 16
        )
        for pin in pattern:
            dut.rxd_i.value = pin
            old_s1 = s1
            old_s2 = s2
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
            s1 = pin
            s2 = old_s1
            await cycles(dut)
            expected = s2 if width == 0 else filt
            assert ((await peek(dut, 0x28)) >> 16) & 1 == expected


@cocotb.test()
async def internal_loopback(dut):
    await reset(dut)
    await write(dut, 0x0C, 3)
    await write(dut, 0x2C, 1)
    await write(dut, 0x10, 0x10)
    dut.rxd_i.value = 0
    await write(dut, 0x00, 0xA6)
    await write(dut, 0x20, 1)
    await cycles(dut, 200)
    assert int(dut.txd_o.value) == 1
    assert (await peek(dut, 0x28)) & 31 == 1
    assert await read(dut, 0x00) == 0xA6
