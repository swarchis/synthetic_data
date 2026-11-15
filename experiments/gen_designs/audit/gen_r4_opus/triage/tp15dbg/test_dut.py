import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


CLK_NS = 10
BTR_FAST = 0x1041


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, value):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = value
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def check_read(dut, addr, expected):
    actual = await read(dut, addr)
    assert actual == expected, (
        "address " + hex(addr) + ": got " + hex(actual)
        + ", expected " + hex(expected)
    )


async def wait_idle(dut, base):
    for unused in range(500):
        status = await read(dut, base + 0x08)
        if (status >> 8) & 15 == 2:
            return
    assert False, "channel did not reach bus idle"


async def wait_tx_done(dut, base):
    for unused in range(1500):
        status = await read(dut, base + 0x08)
        if not (status & 1):
            return
    for a in (0x00,0x08,0x0C,0x10,0x14,0x18,0x20,0x2C,0x30,0x34):
        cocotb.log.info("DBG %03x = %08x" % (a, await read(dut, base+a)))
    assert False, "transmit request did not complete"


async def configure(dut, base, mode):
    await write(dut, base + 0x0C, BTR_FAST)
    await write(dut, base + 0x2C, 0xFFFFFFFF)
    await write(dut, base + 0x00, 1 | mode)
    await write(dut, base + 0x00, mode)


async def load_frame(dut, base, ident, dlc, data0, data1):
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)


def expected_frame(ident, dlc, data0, data1):
    ide = (ident >> 30) & 1
    rtr = (ident >> 29) & 1
    baseid = ident & 0x1FFC0000
    ext = ident & 0x3FFFF if ide else 0
    rxid = baseid | ext | (rtr << 29) | (ide << 30)
    count = 0 if rtr else min(dlc, 8)
    data = data0 | (data1 << 32)
    if count == 0:
        data = 0
    else:
        data &= (1 << (8 * count)) - 1
    return rxid, dlc, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF


async def check_head(dut, base, frame):
    await check_read(dut, base + 0x40, frame[0])
    await check_read(dut, base + 0x44, frame[1])
    await check_read(dut, base + 0x48, frame[2])
    await check_read(dut, base + 0x4C, frame[3])


def bits(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


def transmitted_bits(ident, dlc, data0, data1):
    ide = (ident >> 30) & 1
    rtr = (ident >> 29) & 1
    raw = [0] + bits((ident >> 18) & 0x7FF, 11)
    if ide:
        raw += [1, 1] + bits(ident & 0x3FFFF, 18) + [rtr, 0, 0]
    else:
        raw += [rtr, 0, 0]
    raw += bits(dlc, 4)
    if not rtr:
        data = data0 | (data1 << 32)
        for index in range(min(dlc, 8)):
            raw += bits((data >> (8 * index)) & 255, 8)

    crc = 0
    for bit in raw:
        feedback = bit ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if feedback:
            crc ^= 0x4599
    raw += bits(crc, 15)

    stuffed = []
    previous = None
    run = 0
    for bit in raw:
        stuffed.append(bit)
        if bit == previous:
            run += 1
        else:
            previous = bit
            run = 1
        if run == 5:
            previous = 1 - bit
            stuffed.append(previous)
            run = 1

    # CRC delimiter, transmitter's ACK slot, ACK delimiter, and EOF.
    return stuffed + [1, 1, 1] + [1] * 7


@cocotb.test()
async def apb_registers_and_decode(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0C: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4C: 0,
    }
    for base in (0, 0x100):
        for offset in defaults:
            await check_read(dut, base + offset, defaults[offset])
    await check_read(dut, 0x200, 0x43414E02)
    await check_read(dut, 0x204, 0)

    for addr in (0x50, 0xFC, 0x150, 0x208, 0x2FC, 0x300, 0xFF00):
        await check_read(dut, addr, 0)
        await write(dut, addr, 0xFFFFFFFF)
        await check_read(dut, addr, 0)

    masks = {
        0x0C: 0x37FFF,
        0x10: 0xFF01FF,
        0x24: 0x3FF,
        0x28: 0xFFFFFFFF,
        0x2C: 0xFFFFFFFF,
        0x30: 0x7FFFFFFF,
        0x34: 0xF,
        0x38: 0xFFFFFFFF,
        0x3C: 0xFFFFFFFF,
    }
    rng = Random(703)
    for base in (0, 0x100):
        for offset in masks:
            for value in (0xFFFFFFFF, 0, rng.getrandbits(32)):
                await write(dut, base + offset, value)
                await check_read(dut, base + offset, value & masks[offset])

        # Reads and writes ignore upper address bits and the low two bits.
        await write(dut, 0xA55A0000 | base | 0x2B, 0xA53C197E)
        for low in range(4):
            await check_read(dut, 0xD8120000 | base | 0x28 | low, 0xA53C197E)

        # Read-only and write-only registers.
        for offset in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C):
            before = await read(dut, base + offset)
            await write(dut, base + offset, 0xFFFFFFFF)
            await check_read(dut, base + offset, before)
        await check_read(dut, base + 0x04, 0)

    await write(dut, 0x200, 0)
    await check_read(dut, 0x200, 0x43414E02)

    # Setup alone, an unselected access, and a read access do not write.
    await write(dut, 0x28, 0x12345678)
    for sel, enable, wr in ((1, 0, 1), (0, 1, 1), (1, 1, 0)):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0xDEADBEEF
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = wr
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        await check_read(dut, 0x28, 0x12345678)


@cocotb.test()
async def modes_commands_and_abort(dut):
    await start(dut)
    dut.can_rx_i.value = 0

    await write(dut, 0x04, 1)
    await check_read(dut, 0x08, 0)
    await write(dut, 0x00, 3)
    await write(dut, 0x00, 2)
    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08)) & 1 == 0

    # LISTEN and LOOPBACK cannot change while out of reset.
    await write(dut, 0x00, 4)
    await check_read(dut, 0x00, 2)
    await write(dut, 0x0C, 0)
    await check_read(dut, 0x0C, 0x2281)
    await write(dut, 0x10, 0xFF01FF)
    await check_read(dut, 0x10, 0)

    await write(dut, 0x00, 1)
    await write(dut, 0x00, 1)
    await write(dut, 0x0C, BTR_FAST)
    await write(dut, 0x30, 0x12345678)
    await write(dut, 0x34, 7)
    await write(dut, 0x38, 0x01234567)
    await write(dut, 0x3C, 0x89ABCDEF)
    await write(dut, 0x00, 0)

    # Both command bits together set TXREQ but do not set ABORTP.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 7 == 1
    for offset, value in ((0x30, 0x12345678), (0x34, 7),
                          (0x38, 0x01234567), (0x3C, 0x89ABCDEF)):
        await write(dut, offset, 0xFFFFFFFF)
        await check_read(dut, offset, value)

    await write(dut, 0x04, 2)
    dut.PADDR.value = 0x08
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) & 7 == 5
    await check_read(dut, 0x20, 4)
    assert (await read(dut, 0x08)) & 7 == 0
    await write(dut, 0x20, 4)
    await check_read(dut, 0x20, 0)
    await write(dut, 0x30, 0x76543210)
    await check_read(dut, 0x30, 0x76543210)


@cocotb.test()
async def error_thresholds_and_interrupts(dut):
    await start(dut)
    await write(dut, 0x24, 0x1C0)
    await write(dut, 0x124, 0x1C0)
    previous = 0
    cases = [
        (95, 0), (96, 0), (127, 0), (128, 0), (255, 0),
        (256, 0), (511, 255), (0, 255), (0, 128),
        (0, 127), (0, 96), (0, 95), (0, 0),
    ]
    for tec, rec in cases:
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x10, tec | (rec << 16))
        await check_read(dut, 0x10, tec | (rec << 16))
        flags = ((1 if tec >= 96 or rec >= 96 else 0)
                 | ((1 if (tec >= 128 or rec >= 128) and tec < 256 else 0) << 1)
                 | ((1 if tec >= 256 else 0) << 2))
        status = await read(dut, 0x08)
        assert (status >> 4) & 7 == flags
        assert (status >> 8) & 15 == 0
        expected_irq = (flags ^ previous) << 6
        await check_read(dut, 0x20, expected_irq)
        await check_read(dut, 0x204, 1 if expected_irq else 0)
        assert int(dut.IRQ.value) == (1 if expected_irq else 0)
        previous = flags

    await write(dut, 0x110, 96)
    await check_read(dut, 0x120, 0x40)
    await check_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x124, 0)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x124, 0x40)
    await check_read(dut, 0x204, 2)
    await write(dut, 0x120, 0)
    await check_read(dut, 0x120, 0x40)
    await write(dut, 0x120, 0x40)
    await check_read(dut, 0x204, 0)


@cocotb.test()
async def integration_timing(dut):
    await start(dut)
    await write(dut, 0x0C, BTR_FAST)

    # Leave reset at edge L. Q=2, TSEG1=3, TSEG2=2:
    # sample points are L+8, L+20, ..., L+128.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x08
    for index in range(1, 129):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        state = (int(dut.PRDATA.value) >> 8) & 15
        assert state == (2 if index == 128 else 1), (
            "integration state at L+" + str(index) + " was " + str(state)
        )
        await FallingEdge(dut.PCLK)
    await check_read(dut, 0x1C, 0)


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut)
    await configure(dut, 0, 4)
    await wait_idle(dut, 0)
    assert int(dut.can0_tx_o.value) == 1

    frames = [
        (0x155 << 18, 0, 0x11223344, 0x55667788),
        ((0x7FF << 18) | 0x40000000 | 0x23456, 3, 0xA1B2C3D4, 0x55667788),
        ((0x321 << 18) | 0x20000000, 8, 0xDEADBEEF, 0xCAFEBABE),
        ((0x024 << 18) | 0x40000000 | 0x15555, 15, 0x76543210, 0xFEDCBA98),
        (0x456 << 18, 8, 0x01020304, 0x05060708),
    ]
    expected = []
    for index, frame in enumerate(frames):
        if index == 4:
            await write(dut, 0x20, 0x3FF)
        await load_frame(dut, 0, frame[0], frame[1], frame[2], frame[3])
        cocotb.log.info("DBG index %d" % index)
        await write(dut, 0x04, 1)
        await wait_tx_done(dut, 0)
        assert int(dut.can0_tx_o.value) == 1
        status = await read(dut, 0x08)
        assert (status >> 12) & 7 == min(index + 1, 4)
        if index < 4:
            expected.append(expected_frame(frame[0], frame[1], frame[2], frame[3]))
            assert (await read(dut, 0x20)) & 3 == 3
        else:
            assert (await read(dut, 0x20)) & 0x0B == 0x0A

    # Entering reset mode preserves the FIFO and interrupt status.
    await write(dut, 0x00, 1)
    assert (await read(dut, 0x08) >> 12) & 7 == 4
    assert (await read(dut, 0x20)) & 0x0B == 0x0A
    for index in range(4):
        await check_head(dut, 0, expected[index])
        await write(dut, 0x04, 4)
        assert (await read(dut, 0x08) >> 12) & 7 == 3 - index
    await check_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    await check_head(dut, 0, (0, 0, 0, 0))

    # A rejected frame does not set RXI or enter the FIFO.
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x28, 0)
    await write(dut, 0x2C, 0)
    await write(dut, 0x00, 5)
    await write(dut, 0x00, 4)
    await wait_idle(dut, 0)
    frame = (0x123 << 18, 1, 0xA5, 0)
    await load_frame(dut, 0, frame[0], frame[1], frame[2], frame[3])
    await write(dut, 0x04, 1)
    await wait_tx_done(dut, 0)
    assert (await read(dut, 0x08) >> 12) & 7 == 0
    assert (await read(dut, 0x20)) & 3 == 2

    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x28, frame[0])
    await write(dut, 0x04, 1)
    await wait_tx_done(dut, 0)
    assert (await read(dut, 0x08) >> 12) & 7 == 1
    await check_head(dut, 0, expected_frame(frame[0], frame[1], frame[2], frame[3]))
    assert (await read(dut, 0x20)) & 3 == 3


@cocotb.test()
async def normal_bus_waveform_and_receive(dut):
    await start(dut)
    await configure(dut, 0, 0)
    await configure(dut, 0x100, 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 0x100)

    frames = [
        ((0x153 << 18), 5, 0xFF0012A5, 0x0000003C),
        ((0x6A5 << 18) | 0x40000000 | 0x2A35C, 8, 0x01234567, 0x89ABCDEF),
        ((0x071 << 18) | 0x20000000, 12, 0xFFFFFFFF, 0xFFFFFFFF),
    ]
    for frame in frames:
        ident, dlc, data0, data1 = frame
        await load_frame(dut, 0, ident, dlc, data0, data1)
        await write(dut, 0x04, 1)

        # Find the transmitter's SOF bit start, then inspect each complete
        # nominal bit at its start. The receiver supplies the ACK separately.
        found = False
        for unused in range(200):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            if int(dut.can0_tx_o.value) == 0:
                found = True
                break
        assert found, "SOF not observed"
        expected = transmitted_bits(ident, dlc, data0, data1)
        observed = [0]
        for unused in range(1, len(expected)):
            await ClockCycles(dut.PCLK, 12)
            await ReadOnly()
            observed.append(int(dut.can0_tx_o.value))
        assert observed == expected, (
            "transmit bitstream mismatch for identifier " + hex(ident)
        )

        await wait_tx_done(dut, 0)
        assert (await read(dut, 0x20)) & 2
        assert (await read(dut, 0x120)) & 1
        assert (await read(dut, 0x108) >> 12) & 7 == 1
        await check_head(dut, 0x100, expected_frame(ident, dlc, data0, data1))
        await write(dut, 0x104, 4)
        await check_head(dut, 0x100, (0, 0, 0, 0))
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x120, 0x3FF)
        await wait_idle(dut, 0)


@cocotb.test()
async def asynchronous_reset(dut):
    await start(dut)
    await write(dut, 0x28, 0xDEADBEEF)
    await write(dut, 0x124, 0x3FF)
    await write(dut, 0x110, 128)
    await check_read(dut, 0x204, 2)

    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = 0x28
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await check_read(dut, 0x00, 1)
    await check_read(dut, 0x100, 1)
    await check_read(dut, 0x110, 0)
    await check_read(dut, 0x124, 0)
    await check_read(dut, 0x204, 0)
