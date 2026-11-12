import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from random import Random

CLK_NS = 10


async def start(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def wait_cycles(dut, cycles):
    await ClockCycles(dut.PCLK, cycles)
    await Timer(1, unit="ns")


async def baud_setup(dut, lcr, divisor=2):
    await write(dut, 0x0C, 0x80)
    await write(dut, 0x00, divisor & 255)
    await write(dut, 0x04, (divisor >> 8) & 255)
    await write(dut, 0x34, 0)
    await write(dut, 0x0C, lcr)


def parity_bit(data, width, eps, stick):
    if stick:
        return 0 if eps else 1
    p = 0
    for bit in range(width):
        p ^= (data >> bit) & 1
    return p if eps else 1 - p


async def send_rx(dut, data, width=8, parity=None, stop=1):
    # These tests use divisor 2 and fraction 0: 32 PCLK cycles per bit.
    bits = [0]
    for bit in range(width):
        bits.append((data >> bit) & 1)
    if parity is not None:
        bits.append(parity)
    bits.append(stop)
    await FallingEdge(dut.PCLK)
    for bit in bits:
        dut.rxd_i.value = bit
        await Timer(32 * CLK_NS, unit="ns")
    dut.rxd_i.value = 1
    await Timer(64 * CLK_NS, unit="ns")


@cocotb.test()
async def reset_and_register_access(dut):
    await start(dut)
    expected = {
        0x00: 0, 0x04: 0, 0x08: 1, 0x0C: 0,
        0x10: 0, 0x14: 0x60, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 4,
        0x30: 0x10, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0xFFC: 0,
    }
    for addr in expected:
        assert await peek(dut, addr) == expected[addr], (addr, expected[addr])
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0

    rng = Random(91821)
    for addr, mask in [(0x1C, 255), (0x28, 15), (0x2C, 15),
                       (0x3C, 255), (0x10, 31)]:
        for unused in range(8):
            value = rng.randrange(256)
            # Keep loopback disabled here, to avoid unrelated modem events.
            if addr == 0x10:
                value &= 15
            await write(dut, addr, 0xA5000000 | value)
            assert await peek(dut, addr) == (value & mask)

    await write(dut, 0x04, 0xF0)
    assert await peek(dut, 0x04) == 0x80
    await write(dut, 0x04, 0)
    await write(dut, 0x0C, 0x80)
    await write(dut, 0x00, 0xAB)
    await write(dut, 0x04, 0xCD)
    await write(dut, 0x34, 0xFA)
    assert await peek(dut, 0x00) == 0xAB
    assert await peek(dut, 0x04) == 0xCD
    assert await peek(dut, 0x34) == 0x0A
    await write(dut, 0x0C, 0)
    assert await peek(dut, 0x00) == 0
    assert await peek(dut, 0x04) == 0

    # Address bits [1:0] and [31:12] are ignored.
    await write(dut, 0x1234501F, 0x69)
    assert await peek(dut, 0xFEDCB01D) == 0x69
    await write(dut, 0x40, 0xFF)
    assert await peek(dut, 0x40) == 0
    for addr in [0x14, 0x18, 0x20, 0x24, 0x30]:
        before = await peek(dut, addr)
        await write(dut, addr, 0xFF)
        assert await peek(dut, addr) == before

    # A setup phase alone must not write.
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x1C
    dut.PWDATA.value = 0xF3
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    assert await peek(dut, 0x1C) == 0x69


@cocotb.test()
async def tx_fifo_and_interrupts(dut):
    await start(dut)
    # Halt transmission and enable the 16-entry FIFO.
    await write(dut, 0x38, 1)
    await write(dut, 0x08, 1)
    assert await peek(dut, 0x08) == 0xC1
    await write(dut, 0x04, 0x82)  # PTIME and ETBEI, TET = 0
    assert await peek(dut, 0x08) == 0xC2
    await wait_cycles(dut, 2)
    assert int(dut.IRQ.value) == 1
    assert (await peek(dut, 0x14) & 0x60) == 0x40

    for i in range(16):
        await write(dut, 0x00, i)
        assert await peek(dut, 0x20) == i + 1
    assert (await peek(dut, 0x14) & 0x60) == 0x20
    assert await peek(dut, 0x08) == 0xC1
    await write(dut, 0x00, 0xEE)
    assert await peek(dut, 0x20) == 16

    # TET = 8: a full FIFO still does not request THRE.
    await write(dut, 0x08, 0x31)
    assert await peek(dut, 0x08) == 0xC1
    await write(dut, 0x08, 0x35)  # TX clear, retain FIFO and trigger
    assert await peek(dut, 0x20) == 0
    assert await peek(dut, 0x08) == 0xC2

    # In ordinary mode an IIR read clears the THRE flag.
    await write(dut, 0x04, 0x02)
    assert await read(dut, 0x08) == 0xC2
    assert await peek(dut, 0x08) == 0xC1
    await wait_cycles(dut, 2)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x04, 0x02)
    assert await peek(dut, 0x08) == 0xC2
    await write(dut, 0x00, 0x55)
    assert await peek(dut, 0x08) == 0xC1
    await write(dut, 0x08, 0x05)
    assert await peek(dut, 0x08) == 0xC2

    # Disabling FIFOs empties them; in 16450 mode a full THR is replaced.
    await write(dut, 0x04, 0)
    await write(dut, 0x08, 0)
    assert await peek(dut, 0x08) == 1
    await write(dut, 0x00, 0x12)
    await write(dut, 0x00, 0x34)
    assert await peek(dut, 0x20) == 1
    assert (await peek(dut, 0x14) & 0x60) == 0


@cocotb.test()
async def protection_and_modem(dut):
    await start(dut)
    await write(dut, 0x38, 3)  # HTX, LCRP
    await write(dut, 0x0C, 0x83)  # idle: permitted
    await write(dut, 0x00, 0x12)
    await write(dut, 0x04, 0x34)
    await write(dut, 0x34, 7)
    await write(dut, 0x0C, 3)
    await write(dut, 0x00, 0xA5)
    assert (await peek(dut, 0x30) & 1) == 1
    await write(dut, 0x0C, 0x80)  # refused while busy
    assert await peek(dut, 0x0C) == 3
    assert (await peek(dut, 0x30) & 0x40) != 0
    assert (await peek(dut, 0x08) & 15) == 7
    await wait_cycles(dut, 2)
    assert int(dut.IRQ.value) == 1
    assert (await read(dut, 0x30) & 0x40) != 0
    assert (await peek(dut, 0x08) & 15) == 1

    # Disable protection, enter DLAB, and then exercise protected divisor writes.
    await write(dut, 0x38, 1)
    await write(dut, 0x0C, 0x83)
    await write(dut, 0x38, 3)
    await write(dut, 0x00, 0x99)
    await write(dut, 0x04, 0x88)
    await write(dut, 0x34, 0x0F)
    assert await peek(dut, 0x00) == 0x12
    assert await peek(dut, 0x04) == 0x34
    assert await peek(dut, 0x34) == 7
    assert (await read(dut, 0x30) & 0x40) != 0

    # Clear queued data by changing FIFO mode; clear protection.
    await write(dut, 0x08, 1)
    await write(dut, 0x38, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0x1F)
    await wait_cycles(dut, 3)
    assert await peek(dut, 0x18) == 0xFB
    assert await read(dut, 0x18) == 0xFB
    assert await peek(dut, 0x18) == 0xF0
    await write(dut, 0x10, 0x10)
    await wait_cycles(dut, 3)
    assert await peek(dut, 0x18) == 0x0F
    await write(dut, 0x04, 8)
    assert (await peek(dut, 0x08) & 15) == 0
    assert await read(dut, 0x18) == 0x0F
    assert (await peek(dut, 0x08) & 15) == 1


@cocotb.test()
async def serial_transmit_formats(dut):
    await start(dut)
    await baud_setup(dut, 3)
    cases = [
        (0x03, 0xA5),  # 8N1
        (0x00, 0xD5),  # 5N1
        (0x09, 0xA6),  # 6-bit odd parity
        (0x1A, 0xD3),  # 7-bit even parity
        (0x2B, 0x36),  # stick parity 1
        (0x3F, 0xC9),  # stick parity 0, two stops
    ]
    for lcr, data in cases:
        await write(dut, 0x38, 1)
        await write(dut, 0x0C, lcr)
        await write(dut, 0x00, data)
        await write(dut, 0x38, 0)
        found = False
        for unused in range(12):
            await RisingEdge(dut.PCLK)
            await Timer(1, unit="ns")
            if int(dut.txd_o.value) == 0:
                found = True
                break
        assert found, "transmitter did not start"
        width = 5 + (lcr & 3)
        bits = [0]
        for bit in range(width):
            bits.append((data >> bit) & 1)
        if lcr & 8:
            bits.append(parity_bit(data, width, bool(lcr & 16), bool(lcr & 32)))
        bits.append(1)
        await wait_cycles(dut, 16)
        for index, expected in enumerate(bits):
            if index:
                await wait_cycles(dut, 32)
            assert int(dut.txd_o.value) == expected, (lcr, data, index)
        await wait_cycles(dut, 100)
        assert int(dut.txd_o.value) == 1
        assert (await peek(dut, 0x14) & 0x60) == 0x60


@cocotb.test()
async def receive_fifo_errors_and_timeout(dut):
    await start(dut)
    await baud_setup(dut, 0x1B)  # 8 bits, even parity
    await write(dut, 0x08, 0x41)  # FIFO, RX trigger 4
    await write(dut, 0x2C, 1)
    await write(dut, 0x04, 5)  # received data and line status

    await send_rx(dut, 0x35, parity=parity_bit(0x35, 8, True, False))
    assert await peek(dut, 0x24) == 1
    assert (await peek(dut, 0x14) & 0x9F) == 1
    await wait_cycles(dut, 400)
    assert (await peek(dut, 0x30) & 0x20) != 0
    assert (await peek(dut, 0x08) & 15) == 12

    await send_rx(dut, 0xA6, parity=1 - parity_bit(0xA6, 8, True, False))
    assert await peek(dut, 0x24) == 2
    # Error is present in the FIFO but not latched as PE until it reaches head.
    assert (await peek(dut, 0x14) & 0x84) == 0x80
    assert (await peek(dut, 0x30) & 0x20) != 0
    assert await read(dut, 0x00) == 0x35
    assert (await peek(dut, 0x30) & 0x20) == 0
    assert (await peek(dut, 0x14) & 0x85) == 0x85
    assert (await peek(dut, 0x08) & 15) == 6
    assert (await read(dut, 0x14) & 4) != 0
    assert (await peek(dut, 0x14) & 0x84) == 0x80
    assert await read(dut, 0x00) == 0xA6
    assert (await peek(dut, 0x14) & 0x85) == 0
    assert await read(dut, 0x00) == 0


@cocotb.test()
async def receive_capacity_and_trigger(dut):
    await start(dut)
    await baud_setup(dut, 3)
    await write(dut, 0x08, 0x41)  # trigger 4
    await write(dut, 0x2C, 0)     # no timeout
    await write(dut, 0x04, 1)
    values = [0x11, 0xA2, 0x53, 0xE4]
    for i, value in enumerate(values):
        await send_rx(dut, value)
        assert await peek(dut, 0x24) == i + 1
        code = (await peek(dut, 0x08)) & 15
        assert code == (4 if i == 3 else 1)
    for value in values:
        assert await read(dut, 0x00) == value
    assert await peek(dut, 0x24) == 0

    for i in range(17):
        await send_rx(dut, (i * 13 + 7) & 255)
    assert await peek(dut, 0x24) == 16
    assert (await peek(dut, 0x14) & 2) != 0
    for i in range(16):
        assert await read(dut, 0x00) == ((i * 13 + 7) & 255)
    assert await peek(dut, 0x24) == 0
    assert (await read(dut, 0x14) & 2) != 0
    assert (await peek(dut, 0x14) & 2) == 0

    # Disabled FIFO: the second character replaces the first.
    await write(dut, 0x08, 0)
    await send_rx(dut, 0x42)
    await send_rx(dut, 0x93)
    assert await peek(dut, 0x24) == 1
    assert (await peek(dut, 0x14) & 2) != 0
    assert await read(dut, 0x00) == 0x93


@cocotb.test()
async def address_detection_and_loopback(dut):
    await start(dut)
    await baud_setup(dut, 0x2B)  # 8-bit, stick parity 1
    await write(dut, 0x08, 1)
    await write(dut, 0x3C, 0x52)
    await write(dut, 0x38, 8)

    await send_rx(dut, 0x51, parity=1)
    assert await peek(dut, 0x24) == 0
    assert (await peek(dut, 0x30) & 0x100) == 0
    await send_rx(dut, 0x52, parity=1)
    assert await peek(dut, 0x24) == 1
    assert (await peek(dut, 0x30) & 0x100) != 0
    await write(dut, 0x0C, 0x3B)  # stick parity 0: data character
    await send_rx(dut, 0xA7, parity=0)
    assert await peek(dut, 0x24) == 2
    assert await read(dut, 0x00) == 0x52
    assert await read(dut, 0x00) == 0xA7
    assert (await peek(dut, 0x14) & 4) == 0
    await write(dut, 0x0C, 0x2B)
    await send_rx(dut, 0x33, parity=1)
    assert (await peek(dut, 0x30) & 0x100) == 0
    await write(dut, 0x0C, 0x3B)
    await send_rx(dut, 0x99, parity=0)
    assert await peek(dut, 0x24) == 0

    # Internal loopback sends data to RX while the external TX pin stays high.
    await write(dut, 0x38, 0)
    await write(dut, 0x0C, 3)
    await write(dut, 0x10, 0x10)
    await write(dut, 0x00, 0xC6)
    for unused in range(380):
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        assert int(dut.txd_o.value) == 1
    assert await peek(dut, 0x24) == 1
    assert await read(dut, 0x00) == 0xC6
