import cocotb
from cocotb.triggers import Timer


async def settle():
    await Timer(1, unit="ns")


async def step(dut, count=1):
    for _ in range(count):
        await Timer(4, unit="ns")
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
    await step(dut, 2)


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
    await step(dut)
    dut.PENABLE.value = 1
    await settle()
    value = int(dut.PRDATA.value)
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


def parity_bit(data, n, eps, stick):
    x = 0
    for i in range(n):
        x ^= (data >> i) & 1
    if stick:
        return 0 if eps else 1
    return x if eps else 1 - x


async def send_rx(dut, data, lcr, bad_parity=False, bad_stop=False):
    n = 5 + (lcr & 3)
    bits = [0]
    bits.extend((data >> i) & 1 for i in range(n))
    if lcr & 8:
        p = parity_bit(data, n, bool(lcr & 16), bool(lcr & 32))
        bits.append(p ^ int(bad_parity))
    bits.append(0 if bad_stop else 1)
    for bit in bits:
        dut.rxd_i.value = bit
        await step(dut, 16)
    dut.rxd_i.value = 1
    await step(dut, 24)


def tx_bits(data, lcr):
    n = 5 + (lcr & 3)
    bits = [0]
    bits.extend((data >> i) & 1 for i in range(n))
    if lcr & 8:
        bits.append(parity_bit(data, n, bool(lcr & 16), bool(lcr & 32)))
    bits.append(1)
    if lcr & 4:
        bits.append(1)
    return bits


async def check_tx_frame(dut, data, lcr):
    for bit in tx_bits(data, lcr):
        for _ in range(16):
            assert int(dut.txd_o.value) == bit
            await step(dut)


@cocotb.test()
async def register_map_and_apb(dut):
    await reset(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0

    defaults = [
        (0x00, 0), (0x04, 0), (0x08, 1), (0x0C, 0),
        (0x10, 0), (0x14, 0x60), (0x18, 0), (0x1C, 0),
        (0x20, 0), (0x24, 0), (0x28, 0x10000), (0x2C, 0),
        (0x30, 0), (0xFFC, 0),
    ]
    for addr, expected in defaults:
        assert await read(dut, addr) == expected

    for addr, mask in [
        (0x04, 0x07), (0x0C, 0x7F), (0x10, 0x10),
        (0x1C, 0xFF), (0x20, 0xFFFF), (0x24, 0x0F),
        (0x2C, 0xC1),
    ]:
        for value in [0xFFFFFFFF, 0, 0xA5A55AA5, 0x12345678]:
            await write(dut, addr, value)
            assert await read(dut, addr) == (value & mask)

    await write(dut, 0x1C, 0xAB)
    assert await read(dut, 0xF000101F) == 0xAB
    await write(dut, 0x8000101D, 0x56)
    assert await read(dut, 0x1C) == 0x56

    await write(dut, 0x18, 0xFFFFFFFF)
    await write(dut, 0x30, 0xFFFFFFFF)
    assert await read(dut, 0x18) == 0
    assert await read(dut, 0x30) == 0
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 0)
    await write(dut, 0x28, 0)
    assert (await read(dut, 0x14) & 0x60) == 0x60

    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1C
    await settle()
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await settle()
    assert int(dut.PRDATA.value) == 0x56
    dut.PENABLE.value = 1
    await settle()
    assert int(dut.PRDATA.value) == 0x56
    dut.PWRITE.value = 1
    await settle()
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1

    # Reset must act without a clock edge.
    dut.PSEL.value = 0
    dut.PRESETn.value = 0
    await settle()
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0x14) == 0x60
    assert await peek(dut, 0x28) == 0x10000


@cocotb.test()
async def fifo_control_and_transmitter(dut):
    await reset(dut)
    # No baud ticks: non-FIFO writes replace the existing holding byte.
    await write(dut, 0x00, 0x12)
    await write(dut, 0x00, 0xA5)
    assert (await read(dut, 0x28) & 0x1F00) == 0x100
    assert (await read(dut, 0x14) & 0x60) == 0

    # Enabling FIFO clears both queues.
    await write(dut, 0x2C, 1)
    assert (await read(dut, 0x28) & 0x1F1F) == 0
    assert await read(dut, 0x2C) == 1
    assert await read(dut, 0x08) == 0xC1

    values = [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x7E, 0x13, 0xE4,
              0x21, 0x42, 0x84, 0x18, 0x33, 0xCC, 0xF0, 0x0F]
    for value in values:
        await write(dut, 0x00, value)
    await write(dut, 0x00, 0x69)
    assert (await read(dut, 0x28) & 0x1F00) == 0x1000

    lcr = 0x1F  # 8 data, even parity, two stop bits
    await write(dut, 0x0C, lcr)
    await write(dut, 0x20, 1)
    # The DIV write itself is not a tick when the old divisor was zero.
    await step(dut)
    for value in values:
        await check_tx_frame(dut, value, lcr)
    assert int(dut.txd_o.value) == 1
    assert (await read(dut, 0x28) & 0x41F00) == 0
    assert (await read(dut, 0x14) & 0x60) == 0x60

    await write(dut, 0x20, 0)
    await write(dut, 0x00, 0x11)
    await write(dut, 0x00, 0x22)
    await write(dut, 0x2C, 0x85)
    assert await read(dut, 0x2C) == 0x81
    assert (await read(dut, 0x28) & 0x1F00) == 0
    await write(dut, 0x00, 0x33)
    await write(dut, 0x2C, 0)
    assert (await read(dut, 0x28) & 0x1F00) == 0


@cocotb.test()
async def transmit_formats_and_pin_controls(dut):
    await reset(dut)
    await write(dut, 0x20, 1)
    for wls in range(4):
        for mode in [0, 8, 0x18, 0x28, 0x38]:
            for stop in [0, 4]:
                lcr = wls | mode | stop
                data = (0x96 ^ (wls * 19) ^ mode) & 0xFF
                await write(dut, 0x0C, lcr)
                await write(dut, 0x00, data)
                await step(dut)
                await check_tx_frame(dut, data, lcr)
                assert int(dut.txd_o.value) == 1

    await write(dut, 0x0C, 0x40)
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x10, 0x10)
    assert int(dut.txd_o.value) == 1
    await write(dut, 0x10, 0)
    assert int(dut.txd_o.value) == 0
    await write(dut, 0x0C, 0)
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def receiver_formats_and_errors(dut):
    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x2C, 1)

    for wls in range(4):
        for mode in [0, 8, 0x18, 0x28, 0x38]:
            lcr = wls | mode
            data = (0xD3 ^ (wls * 37) ^ mode) & 0xFF
            await write(dut, 0x0C, lcr)
            await send_rx(dut, data, lcr)
            assert (await read(dut, 0x28) & 0x1F) == 1
            assert await read(dut, 0x00) == (data & ((1 << (5 + wls)) - 1))
            assert (await read(dut, 0x14) & 0x9F) == 0

    # A short low pulse is rejected by the start-bit majority vote.
    dut.rxd_i.value = 0
    await step(dut, 4)
    dut.rxd_i.value = 1
    await step(dut, 180)
    assert (await read(dut, 0x28) & 0x1F) == 0

    lcr = 0x1B  # 8 data bits, even parity
    await write(dut, 0x0C, lcr)
    await send_rx(dut, 0x35, lcr)
    await send_rx(dut, 0xA6, lcr, bad_parity=True)
    await send_rx(dut, 0x53, lcr, bad_stop=True)
    await send_rx(dut, 0x00, lcr, bad_stop=True)
    assert (await read(dut, 0x28) & 0x1F) == 4
    assert (await read(dut, 0x14) & 0x9F) == 0x81

    assert await read(dut, 0x00) == 0x35
    assert (await read(dut, 0x14) & 0x9F) == 0x85
    # Reading LSR clears the sticky error, even while the bad entry is head.
    assert (await read(dut, 0x14) & 0x9F) == 0x81
    assert await read(dut, 0x00) == 0x1A6
    assert (await read(dut, 0x14) & 0x9F) == 0x89
    assert await read(dut, 0x00) == 0x253
    assert (await read(dut, 0x14) & 0x9F) == 0x99
    assert await read(dut, 0x00) == 0x600
    assert (await read(dut, 0x14) & 0x9F) == 0
    assert await read(dut, 0x00) == 0


@cocotb.test()
async def receive_overrun_and_fifo_clears(dut):
    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x0C, 3)
    await send_rx(dut, 0x12, 3)
    await send_rx(dut, 0x34, 3)
    assert (await read(dut, 0x14) & 0x83) == 3
    assert await read(dut, 0x00) == 0x34
    assert (await read(dut, 0x14) & 3) == 0

    await write(dut, 0x2C, 1)
    for value in range(17):
        await send_rx(dut, value + 0x40, 3)
    assert (await read(dut, 0x28) & 0x1F) == 16
    assert (await read(dut, 0x14) & 3) == 3
    for value in range(16):
        assert await read(dut, 0x00) == value + 0x40
    assert await read(dut, 0x00) == 0

    await send_rx(dut, 0x5A, 3)
    await write(dut, 0x2C, 3)
    assert await read(dut, 0x2C) == 1
    assert (await read(dut, 0x28) & 0x1F) == 0

    await send_rx(dut, 0x5B, 3)
    await write(dut, 0x2C, 0)
    assert (await read(dut, 0x28) & 0x1F) == 0


@cocotb.test()
async def interrupts_and_timeout(dut):
    await reset(dut)
    # Enabling ETBEI while empty sets THRIP; IRQ follows pending by an edge.
    await write(dut, 0x04, 2)
    assert (await peek(dut, 0x28) & 0x100000) != 0
    assert await peek(dut, 0x08) == 2
    await step(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x08) == 2
    assert (await peek(dut, 0x28) & 0x100000) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x00, 0x55)
    assert (await peek(dut, 0x28) & 0x100000) == 0
    await write(dut, 0x20, 1)
    await step(dut, 3)
    assert (await peek(dut, 0x28) & 0x100000) != 0
    assert await read(dut, 0x08) == 2

    # Reset to isolate the receive interrupt and exact timeout timing.
    await reset(dut)
    await write(dut, 0x20, 1)
    await write(dut, 0x0C, 0)  # LIMIT = 64 * 7
    await write(dut, 0x2C, 0x41)  # FIFO enabled, trigger 4
    await write(dut, 0x04, 5)
    await send_rx(dut, 0x11, 0)
    await send_rx(dut, 0x12, 0)
    assert (await peek(dut, 0x28) & 0x1F) == 2

    # Popping an entry resets the timeout counter at the access edge.
    assert await read(dut, 0x00) == 0x11
    await step(dut, 447)
    assert (await peek(dut, 0x28) & 0x80000) == 0
    await step(dut)
    assert (await peek(dut, 0x28) & 0x80000) != 0
    assert await peek(dut, 0x08) == 0xCC
    await step(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x00) == 0x12
    assert (await peek(dut, 0x28) & 0x80000) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 0

    for value in [1, 2, 3, 4]:
        await send_rx(dut, value, 0)
    assert await peek(dut, 0x08) == 0xC4
    await step(dut)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 0x00) == 1
    assert (await peek(dut, 0x08) & 15) == 1

    # Line status has priority over received-data and timeout.
    print("AUDIT tf6 FCR before =", hex(await peek(dut, 0x2C)))
    await write(dut, 0x2C, 0x43)
    await send_rx(dut, 0, 0, bad_stop=True)
    assert (await peek(dut, 0x08) & 15) == 6
    assert (await read(dut, 0x14) & 0x18) == 0x18
    assert (await peek(dut, 0x08) & 15) == 1


@cocotb.test()
async def receive_filter_and_loopback(dut):
    await reset(dut)
    # Model the synchronizer and filter at every edge. The receiver itself
    # is irrelevant here because the divisor remains zero.
    s1 = 1
    s2 = 1
    filt = 1
    counter = 0
    for width in [0, 1, 2, 3, 15]:
        dut.rxd_i.value = 1
        await step(dut, 20)
        s1 = 1
        s2 = 1
        filt = 1
        counter = 0
        await write(dut, 0x24, width)
        for pin, duration in [(0, 1), (1, 2), (0, 7), (1, 3),
                              (0, 20), (1, 20), (0, 2), (1, 20)]:
            dut.rxd_i.value = pin
            for _ in range(duration):
                old_s1 = s1
                old_s2 = s2
                d = old_s2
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
                s1 = pin
                s2 = old_s1
                await step(dut)
                expected = s2 if width == 0 else filt
                assert ((await peek(dut, 0x28)) >> 16) & 1 == expected

    await write(dut, 0x24, 0)
    await write(dut, 0x10, 0x10)
    await write(dut, 0x0C, 0x40)
    assert int(dut.txd_o.value) == 1
    assert ((await peek(dut, 0x28)) >> 16) & 1 == 0
    await write(dut, 0x0C, 0)
    assert ((await peek(dut, 0x28)) >> 16) & 1 == 1

    # Internal loopback receives TXS while the external output remains high.
    await write(dut, 0x0C, 3)
    await write(dut, 0x20, 1)
    await write(dut, 0x00, 0xA6)
    await step(dut, 200)
    assert int(dut.txd_o.value) == 1
    assert (await read(dut, 0x28) & 0x1F) == 1
    assert await read(dut, 0x00) == 0xA6
