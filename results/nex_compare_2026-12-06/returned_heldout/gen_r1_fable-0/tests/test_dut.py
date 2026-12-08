import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, address, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = address
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, address):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = address
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


@cocotb.test()
async def registers_and_fifo(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    for address, value in ((4, 0), (8, 1), (12, 0), (16, 0), (20, 0x60),
                           (28, 0), (32, 0), (36, 0), (40, 0x10000), (44, 0)):
        assert await read(dut, address) == value
    for address, mask in ((4, 7), (12, 0x7f), (16, 0x10), (28, 0xff), (32, 0xffff), (36, 0xf)):
        # Keep baud disabled and avoid forcing break until its dedicated check.
        value = 0 if address in (4, 12, 16, 32) else 0xffffa5a5
        await write(dut, address, value)
        assert await read(dut, address + 0x1003) == (value & mask)
    await write(dut, 44, 1)
    for value in range(20):
        await write(dut, 0, value)
    assert (await read(dut, 40) >> 8) & 31 == 16
    await write(dut, 44, 5)
    assert (await read(dut, 40) >> 8) & 31 == 0
    await write(dut, 12, 0x40)
    assert int(dut.txd_o.value) == 0
    await write(dut, 16, 0x10)
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def loopback_fifo_and_interrupt(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 12, 3)
    await write(dut, 16, 0x10)
    await write(dut, 32, 1)
    await write(dut, 4, 1)
    for value in (0xa5, 0x39, 0x81):
        await write(dut, 0, value)
    await ClockCycles(dut.PCLK, 550)
    assert int(dut.IRQ.value) == 1
    assert (await read(dut, 8)) & 15 == 4
    for value in (0xa5, 0x39, 0x81):
        assert await read(dut, 0) == value
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.IRQ.value) == 0


async def serial_frame(dut, data, width=8, parity=None, stop=1):
    """Drive an external frame at DIV=1, with 16 clocks per bit."""
    bits = [0] + [(data >> i) & 1 for i in range(width)]
    if parity is not None:
        bits.append(parity)
    bits.append(stop)
    for bit in bits:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = bit
        await ClockCycles(dut.PCLK, 16)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 5)


def even_parity(value, width):
    return sum((value >> i) & 1 for i in range(width)) & 1


@cocotb.test()
async def receive_formats_and_parity(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 32, 1)
    # No parity, odd, even, stick-one and stick-zero; all four widths.
    for lcr, width, value, parity in (
        (0x00, 5, 0xf5, None), (0x09, 6, 0xda, 0),
        (0x1a, 7, 0xd3, 0), (0x2b, 8, 0xa6, 1),
        (0x3b, 8, 0x69, 0), (0x07, 8, 0x83, None),
    ):
        await write(dut, 12, lcr)
        await serial_frame(dut, value, width, parity)
        status = await read(dut, 20)
        assert status & 0x9f == 1, (lcr, status)
        received = await read(dut, 0)
        assert received == value & ((1 << width) - 1), (lcr, received)


@cocotb.test()
async def parity_error_fifo_head_and_priority(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 12, 0x1b)
    await write(dut, 32, 1)
    await write(dut, 4, 5)
    for value, bad in ((0x35, 0), (0x63, 1), (0xa6, 0)):
        await serial_frame(dut, value, 8, even_parity(value, 8) ^ bad)
    assert (await read(dut, 8)) & 15 == 4
    assert (await read(dut, 20)) & 0x9f == 0x81
    assert await read(dut, 0) == 0x35
    assert (await read(dut, 8)) & 15 == 6
    assert (await read(dut, 20)) & 0x9f == 0x85
    assert (await read(dut, 20)) & 0x9f == 0x81
    assert (await read(dut, 8)) & 15 == 4
    assert await read(dut, 0) == 0x163
    assert (await read(dut, 20)) & 0x9f == 1
    assert await read(dut, 0) == 0xa6


@cocotb.test()
async def framing_break_and_recovery(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 12, 3)
    await write(dut, 32, 1)
    await serial_frame(dut, 0x56, stop=0)
    assert (await read(dut, 20)) & 0x9f == 0x89
    assert await read(dut, 0) == 0x256
    await ClockCycles(dut.PCLK, 30)
    await serial_frame(dut, 0, stop=0)
    assert (await read(dut, 20)) & 0x9f == 0x99
    assert await read(dut, 0) == 0x600
    await ClockCycles(dut.PCLK, 30)
    await serial_frame(dut, 0xa5)
    assert (await read(dut, 20)) & 0x9f == 1
    assert await read(dut, 0) == 0xa5


@cocotb.test()
async def receive_overrun_and_fifo_capacity(dut):
    await start(dut)
    await write(dut, 12, 3)
    await write(dut, 32, 1)
    await serial_frame(dut, 0x12)
    await serial_frame(dut, 0xa7)
    assert (await read(dut, 20)) & 0x83 == 3
    assert await read(dut, 0) == 0xa7
    assert (await read(dut, 20)) & 2 == 0
    await write(dut, 44, 7)
    for value in range(17):
        await serial_frame(dut, value)
    assert (await read(dut, 40)) & 31 == 16
    assert (await read(dut, 20)) & 0x83 == 3
    for value in range(16):
        assert await read(dut, 0) == value
    assert await read(dut, 0) == 0


@cocotb.test()
async def receive_trigger_and_timeout(dut):
    await start(dut)
    await write(dut, 44, 0x47)
    await write(dut, 12, 3)
    await write(dut, 32, 1)
    await write(dut, 4, 1)
    for value in (0x11, 0x22, 0x33):
        await serial_frame(dut, value)
    assert (await read(dut, 8)) & 15 == 1
    await serial_frame(dut, 0x44)
    assert (await read(dut, 8)) & 15 == 4
    assert await read(dut, 0) == 0x11
    await ClockCycles(dut.PCLK, 700)
    assert (await read(dut, 40)) & (1 << 19)
    assert (await read(dut, 8)) & 15 == 12
    assert await read(dut, 0) == 0x22
    assert (await read(dut, 40)) & (1 << 19) == 0


@cocotb.test()
async def false_start_and_glitch_filter(dut):
    await start(dut)
    await write(dut, 12, 3)
    await write(dut, 32, 1)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 40)
    assert (await read(dut, 40)) & 31 == 0
    await write(dut, 36, 5)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 10)
    assert (await read(dut, 40)) & (1 << 16)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 10)
    assert (await read(dut, 40)) & (1 << 16) == 0
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 200)
    assert (await read(dut, 40)) & (1 << 16)


@cocotb.test()
async def transmit_fifo_replacement_and_thre_interrupt(dut):
    await start(dut)
    await write(dut, 0, 0x12)
    await write(dut, 0, 0x34)
    assert (await read(dut, 40) >> 8) & 31 == 1
    await write(dut, 44, 1)
    assert (await read(dut, 40) >> 8) & 31 == 0
    await write(dut, 4, 2)
    assert (await read(dut, 8)) & 15 == 2
    assert (await read(dut, 8)) & 15 == 1
    await write(dut, 0, 0x55)
    assert (await read(dut, 20)) & 0x60 == 0
    await write(dut, 44, 5)
    assert (await read(dut, 8)) & 15 == 2
    assert (await read(dut, 20)) & 0x60 == 0x60


async def check_tx_frame(dut, bits):
    for attempt in range(64):
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) == 0:
            break
    else:
        assert False, "TX start bit did not appear"
    await ClockCycles(dut.PCLK, 8)
    for index, expected in enumerate(bits):
        await ReadOnly()
        actual = int(dut.txd_o.value)
        assert actual == expected, (index, expected, actual)
        if index + 1 < len(bits):
            await ClockCycles(dut.PCLK, 16)


@cocotb.test()
async def transmit_pin_frames(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 32, 1)
    for lcr, value, bits in (
        (3, 0xa5, [0, 1, 0, 1, 0, 0, 1, 0, 1, 1]),
        (0x3c, 0x15, [0, 1, 0, 1, 0, 1, 0, 1, 1]),
    ):
        await write(dut, 12, lcr)
        monitor = cocotb.start_soon(check_tx_frame(dut, bits))
        await write(dut, 0, value)
        await monitor
        await ClockCycles(dut.PCLK, 40)


@cocotb.test()
async def apb_setup_gating_and_unmapped(dut):
    await start(dut)
    await write(dut, 28, 0xa6)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 28
    dut.PWDATA.value = 0x55
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PWRITE.value = 0
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0xa6
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    await write(dut, 0x30, 0xffffffff)
    assert await read(dut, 0x30) == 0
    assert await read(dut, 0x101f) == 0xa6


@cocotb.test()
async def break_with_wrong_odd_parity(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 12, 0x0b)
    await write(dut, 32, 1)
    await serial_frame(dut, 0, parity=0, stop=0)
    assert (await read(dut, 20)) & 0x9f == 0x9d
    assert await read(dut, 0) == 0x700
    assert (await read(dut, 20)) & 0x9f == 0


@cocotb.test()
async def trigger_levels_and_fifo_wrap(dut):
    await start(dut)
    await write(dut, 12, 3)
    await write(dut, 32, 1)
    await write(dut, 4, 1)
    for select, threshold in enumerate((1, 4, 8, 14)):
        await write(dut, 44, (select << 6) | 3)
        for value in range(threshold):
            await serial_frame(dut, value + 0x20)
            assert (await read(dut, 8)) & 15 == (4 if value + 1 >= threshold else 1)
        assert await read(dut, 0) == 0x20
        assert (await read(dut, 8)) & 15 == 1

    await write(dut, 44, 3)
    for value in range(12):
        await serial_frame(dut, value)
    for value in range(8):
        assert await read(dut, 0) == value
    for value in range(12, 24):
        await serial_frame(dut, value)
    assert (await read(dut, 40)) & 31 == 16
    await serial_frame(dut, 0xee)
    assert (await read(dut, 20)) & 2
    for value in range(8, 24):
        assert await read(dut, 0) == value
    assert await read(dut, 0) == 0


@cocotb.test()
async def error_latch_survives_fifo_clear(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 12, 0x1b)
    await write(dut, 32, 1)
    await serial_frame(dut, 0x55, parity=even_parity(0x55, 8))
    await serial_frame(dut, 0x36, parity=even_parity(0x36, 8) ^ 1)
    assert (await read(dut, 20)) & 0x85 == 0x81
    assert await read(dut, 0) == 0x55
    await write(dut, 44, 3)
    assert (await read(dut, 20)) & 0x85 == 0x04
    assert (await read(dut, 20)) & 0x85 == 0


@cocotb.test()
async def divisor_three_tx_bit_boundaries(dut):
    await start(dut)
    await write(dut, 12, 3)
    await write(dut, 32, 3)
    await write(dut, 0, 0x55)
    for attempt in range(32):
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) == 0:
            break
    else:
        assert False, "TX start did not appear"
    bits = (0, 1, 0, 1, 0, 1, 0, 1, 0, 1)
    for cycle in range(480):
        assert int(dut.txd_o.value) == bits[cycle // 48], cycle
        await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def asynchronous_reset_during_activity(dut):
    await start(dut)
    await write(dut, 28, 0xa5)
    await write(dut, 12, 0x40)
    await write(dut, 0, 0x5a)
    assert int(dut.txd_o.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PWRITE.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 28
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0xa5
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PRESETn.value = 1
    assert await read(dut, 12) == 0
    assert await read(dut, 40) == 0x10000
    assert await read(dut, 20) == 0x60


@cocotb.test()
async def interrupt_priority_preserves_thre_latch(dut):
    await start(dut)
    await write(dut, 44, 7)
    await write(dut, 12, 0x1b)
    await write(dut, 32, 1)
    await write(dut, 4, 7)
    await serial_frame(dut, 0x53, parity=even_parity(0x53, 8) ^ 1)
    assert (await read(dut, 8)) & 15 == 6
    assert (await read(dut, 40)) & (1 << 20)
    assert (await read(dut, 20)) & 4
    assert (await read(dut, 8)) & 15 == 4
    assert (await read(dut, 40)) & (1 << 20)
    assert await read(dut, 0) == 0x153
    assert (await read(dut, 8)) & 15 == 2
    assert (await read(dut, 8)) & 15 == 1
