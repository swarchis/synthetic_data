import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, Timer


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
async def divisor_registers_modem_and_fifo(dut):
    await start(dut)
    for address, value in ((4, 0), (8, 1), (12, 0), (16, 0), (20, 0x60),
                           (24, 0), (28, 0), (32, 0), (36, 0), (40, 0),
                           (44, 4), (48, 0x10), (52, 0), (56, 0), (60, 0)):
        assert await read(dut, address) == value
    for address, value, mask in ((28, 0x1234a5, 0xff), (40, 0xff, 0xf),
                                  (44, 0xf5, 0xf), (52, 0xf9, 0xf), (60, 0x69, 0xff)):
        await write(dut, address, value)
        assert await read(dut, address + 0x1003) == value & mask
    await write(dut, 12, 0x80)
    await write(dut, 0, 0x34)
    await write(dut, 4, 0x12)
    assert await read(dut, 0) == 0x34
    assert await read(dut, 4) == 0x12
    await write(dut, 12, 0)
    assert await read(dut, 4) == 0
    await write(dut, 16, 0x1f)
    await ClockCycles(dut.PCLK, 4)
    assert await read(dut, 24) == 0xfb
    assert await read(dut, 24) == 0xf0
    await write(dut, 16, 0x10)
    await ClockCycles(dut.PCLK, 4)
    assert await read(dut, 24) == 0x0f


@cocotb.test()
async def loopback_8n1(dut):
    await start(dut)
    await write(dut, 8, 7)
    await write(dut, 12, 0x83)
    await write(dut, 0, 1)
    await write(dut, 4, 0)
    await write(dut, 12, 3)
    await write(dut, 16, 0x10)
    await write(dut, 4, 1)
    for value in (0xa5, 0x39, 0x81):
        await write(dut, 0, value)
    await ClockCycles(dut.PCLK, 550)
    assert int(dut.IRQ.value) == 1
    assert await read(dut, 36) == 3
    assert (await read(dut, 8)) & 15 == 4
    for value in (0xa5, 0x39, 0x81):
        assert await read(dut, 0) == value
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.IRQ.value) == 0


async def serial_frame(dut, data, width=8, parity=None, stop=1):
    """Drive an external frame at D=1 and DLF=0."""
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


async def enable_baud(dut, lcr=3):
    await write(dut, 12, lcr | 0x80)
    await write(dut, 0, 1)
    await write(dut, 4, 0)
    await write(dut, 12, lcr)


@cocotb.test()
async def receive_formats_and_parity(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut)
    for lcr, width, value, parity in (
        (0x00, 5, 0xf5, None), (0x09, 6, 0xda, 0),
        (0x1a, 7, 0xd3, 0), (0x2b, 8, 0xa6, 1),
        (0x3b, 8, 0x69, 0), (0x07, 8, 0x83, None),
    ):
        await write(dut, 12, lcr)
        await serial_frame(dut, value, width, parity)
        status = await read(dut, 20)
        assert status & 0x9f == 1, (lcr, status)
        assert await read(dut, 0) == value & ((1 << width) - 1)


@cocotb.test()
async def parity_error_fifo_head_and_priority(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut, 0x1b)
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
    assert await read(dut, 0) == 0x63
    assert (await read(dut, 20)) & 0x9f == 1
    assert await read(dut, 0) == 0xa6


@cocotb.test()
async def framing_break_and_recovery(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut)
    await serial_frame(dut, 0x56, stop=0)
    assert (await read(dut, 20)) & 0x9f == 0x89
    assert await read(dut, 0) == 0x56
    # A non-break FE resynchronizes, so allow and flush the next candidate.
    await ClockCycles(dut.PCLK, 200)
    await write(dut, 8, 3)
    await read(dut, 20)
    await serial_frame(dut, 0, stop=0)
    assert (await read(dut, 20)) & 0x9f == 0x99
    assert await read(dut, 0) == 0
    await ClockCycles(dut.PCLK, 30)
    await serial_frame(dut, 0xa5)
    assert (await read(dut, 20)) & 0x9f == 1
    assert await read(dut, 0) == 0xa5


@cocotb.test()
async def receive_overrun_and_fifo_capacity(dut):
    await start(dut)
    await enable_baud(dut)
    await serial_frame(dut, 0x12)
    await serial_frame(dut, 0xa7)
    assert (await read(dut, 20)) & 0x83 == 3
    assert await read(dut, 0) == 0xa7
    assert (await read(dut, 20)) & 2 == 0
    await write(dut, 8, 7)
    for value in range(17):
        await serial_frame(dut, value)
    assert await read(dut, 36) == 16
    assert (await read(dut, 20)) & 0x83 == 3
    for value in range(16):
        assert await read(dut, 0) == value
    assert await read(dut, 0) == 0


@cocotb.test()
async def receive_trigger_and_timeout(dut):
    await start(dut)
    await write(dut, 8, 0x47)
    await enable_baud(dut)
    await write(dut, 4, 1)
    for value in (0x11, 0x22, 0x33):
        await serial_frame(dut, value)
    assert (await read(dut, 8)) & 15 == 1
    await serial_frame(dut, 0x44)
    assert (await read(dut, 8)) & 15 == 4
    assert await read(dut, 0) == 0x11
    await ClockCycles(dut.PCLK, 700)
    assert (await read(dut, 48)) & 0x20
    assert (await read(dut, 8)) & 15 == 12
    assert await read(dut, 0) == 0x22
    assert (await read(dut, 48)) & 0x20 == 0


@cocotb.test()
async def auto_address_matching(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut, 0x3b)
    await write(dut, 60, 0x42)
    await write(dut, 56, 8)
    await serial_frame(dut, 0x55, parity=0)
    assert await read(dut, 36) == 0
    await serial_frame(dut, 0x42, parity=1)
    assert (await read(dut, 48)) & 0x100
    await serial_frame(dut, 0xa5, parity=0)
    assert await read(dut, 36) == 2
    assert (await read(dut, 20)) & 0x9f == 1
    assert await read(dut, 0) == 0x42
    assert await read(dut, 0) == 0xa5
    await serial_frame(dut, 0x43, parity=1)
    assert (await read(dut, 48)) & 0x100 == 0
    await serial_frame(dut, 0x33, parity=0)
    assert await read(dut, 36) == 0


@cocotb.test()
async def halt_protection_and_busy_interrupt(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut)
    await write(dut, 56, 3)
    await write(dut, 0, 0x5a)
    await ClockCycles(dut.PCLK, 30)
    assert await read(dut, 32) == 1
    assert int(dut.txd_o.value) == 1
    await write(dut, 12, 0x1b)
    assert await read(dut, 12) == 3
    assert (await read(dut, 8)) & 15 == 7
    assert (await read(dut, 48)) & 0x41 == 0x41
    assert (await read(dut, 8)) & 15 == 1
    await write(dut, 56, 0)
    await ClockCycles(dut.PCLK, 200)
    assert await read(dut, 32) == 0
    assert (await read(dut, 20)) & 0x60 == 0x60


@cocotb.test()
async def receive_noise_majority_and_filter(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut)
    # A one-clock pin spike reaches exactly one of the majority samples.
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 16)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 7)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 1)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 8)
    for bit in range(1, 8):
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = (0xa4 >> bit) & 1
        await ClockCycles(dut.PCLK, 16)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 21)
    assert (await read(dut, 48)) & 0x80
    assert (await read(dut, 48)) & 0x80 == 0
    assert (await read(dut, 20)) & 0x9f == 1
    assert await read(dut, 0) == 0xa4
    await write(dut, 40, 5)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 10)
    assert (await read(dut, 48)) & 0x10
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 10)
    assert (await read(dut, 48)) & 0x10 == 0
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 30)


@cocotb.test()
async def programmable_tx_threshold_and_halt(dut):
    await start(dut)
    await write(dut, 8, 0x37)
    await write(dut, 56, 1)
    await write(dut, 4, 0x82)
    for value in range(8):
        await write(dut, 0, value)
    assert (await read(dut, 8)) & 15 == 2
    await write(dut, 0, 8)
    assert (await read(dut, 8)) & 15 == 1
    for value in range(9, 16):
        await write(dut, 0, value)
    assert (await read(dut, 20)) & 0x20
    assert await read(dut, 32) == 16
    await write(dut, 8, 0x35)
    assert await read(dut, 32) == 0
    assert (await read(dut, 8)) & 15 == 2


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
    await write(dut, 8, 7)
    await enable_baud(dut)
    for lcr, value, bits in (
        (3, 0xa5, [0, 1, 0, 1, 0, 0, 1, 0, 1, 1]),
        (0x3c, 0x15, [0, 1, 0, 1, 0, 1, 0, 1]),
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
    dut.PSEL.value = 0
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0xa6
    await write(dut, 0x40, 0xffffffff)
    assert await read(dut, 0x40) == 0
    assert await read(dut, 0x101f) == 0xa6


@cocotb.test()
async def break_suppresses_parity_error(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut, 0x0b)
    await serial_frame(dut, 0, parity=0, stop=0)
    assert (await read(dut, 20)) & 0x9f == 0x99
    assert await read(dut, 0) == 0
    assert (await read(dut, 20)) & 0x9f == 0


@cocotb.test()
async def timeout_latch_and_priority(dut):
    await start(dut)
    await write(dut, 8, 0xc7)
    await enable_baud(dut)
    await write(dut, 4, 1)
    await serial_frame(dut, 0x31)
    await ClockCycles(dut.PCLK, 700)
    assert (await read(dut, 48)) & 0x20
    assert (await read(dut, 8)) & 15 == 12
    await write(dut, 44, 0)
    await serial_frame(dut, 0x32)
    assert (await read(dut, 48)) & 0x20
    assert (await read(dut, 8)) & 15 == 12
    assert await read(dut, 0) == 0x31
    assert (await read(dut, 48)) & 0x20 == 0
    assert (await read(dut, 8)) & 15 == 1


@cocotb.test()
async def fifo_wrap_and_trigger_boundaries(dut):
    await start(dut)
    await enable_baud(dut)
    await write(dut, 4, 1)
    for select, threshold in enumerate((1, 4, 8, 14)):
        await write(dut, 8, (select << 6) | 3)
        for value in range(threshold):
            await serial_frame(dut, value + 0x20)
            assert (await read(dut, 8)) & 15 == (4 if value + 1 >= threshold else 1)
        assert await read(dut, 0) == 0x20
        assert (await read(dut, 8)) & 15 == 1
    await write(dut, 8, 3)
    for value in range(12):
        await serial_frame(dut, value)
    for value in range(8):
        assert await read(dut, 0) == value
    for value in range(12, 24):
        await serial_frame(dut, value)
    assert await read(dut, 36) == 16
    await serial_frame(dut, 0xee)
    assert (await read(dut, 20)) & 2
    for value in range(8, 24):
        assert await read(dut, 0) == value
    assert await read(dut, 0) == 0


@cocotb.test()
async def halted_break_request_and_frame_timing(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut)
    await write(dut, 56, 5)
    await write(dut, 0, 0xa5)
    await ClockCycles(dut.PCLK, 20)
    assert await read(dut, 56) == 5
    assert await read(dut, 32) == 1
    assert int(dut.txd_o.value) == 1
    await write(dut, 56, 1)
    assert await read(dut, 56) == 5
    await write(dut, 56, 0)
    for attempt in range(32):
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) == 0:
            break
    else:
        assert False, "break frame did not start"
    for cycle in range(192):
        assert int(dut.txd_o.value) == (0 if cycle < 160 else 1), cycle
        await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 0
    await ClockCycles(dut.PCLK, 170)
    assert await read(dut, 32) == 0
    assert await read(dut, 56) == 0


@cocotb.test()
async def asynchronous_reset_during_activity(dut):
    await start(dut)
    await write(dut, 28, 0xa5)
    await write(dut, 12, 0x40)
    await write(dut, 0, 0x5a)
    assert int(dut.txd_o.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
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
    dut.PRESETn.value = 1
    assert await read(dut, 12) == 0
    assert await read(dut, 32) == 0
    assert await read(dut, 48) == 0x10
    assert await read(dut, 20) == 0x60


@cocotb.test()
async def protected_divisor_writes(dut):
    await start(dut)
    await write(dut, 8, 7)
    await enable_baud(dut)
    await write(dut, 56, 1)
    await write(dut, 0, 0x5a)
    await write(dut, 12, 0x83)
    await write(dut, 56, 3)
    await write(dut, 0, 0x22)
    await write(dut, 4, 0x33)
    await write(dut, 52, 0x0f)
    await write(dut, 12, 0)
    assert await read(dut, 0) == 1
    assert await read(dut, 4) == 0
    assert await read(dut, 52) == 0
    assert await read(dut, 12) == 0x83
    assert await read(dut, 32) == 1
    assert (await read(dut, 8)) & 15 == 7
    assert (await read(dut, 48)) & 0x41 == 0x41
    assert (await read(dut, 8)) & 15 == 1


@cocotb.test()
async def fractional_divisor_bit_boundaries(dut):
    await start(dut)
    await write(dut, 12, 0x83)
    await write(dut, 52, 8)
    await write(dut, 0, 1)
    await write(dut, 4, 0)
    await write(dut, 12, 3)
    await write(dut, 0, 0x55)
    for attempt in range(32):
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) == 0:
            break
    else:
        assert False, "TX start did not appear"
    bits = (0, 1, 0, 1, 0, 1, 0, 1, 0, 1)
    for cycle in range(240):
        assert int(dut.txd_o.value) == bits[cycle // 24], cycle
        await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 1
