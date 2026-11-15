import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


CLK_NS = 10
FAST_BTR = 0x1241


async def start(dut, rx=1):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = rx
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
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def check_read(dut, addr, expected):
    value = await read(dut, addr)
    assert value == expected, (
        "address 0x%x: got 0x%x, expected 0x%x" % (addr, value, expected)
    )


async def configure_loopback(dut, base):
    await write(dut, base + 0x0C, FAST_BTR)
    await write(dut, base + 0x2C, 0xFFFFFFFF)
    await write(dut, base + 0x00, 5)
    await write(dut, base + 0x00, 4)


async def send_frame(dut, base, ident, dlc, data0, data1):
    await write(dut, base + 0x20, 0x3FF)
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)
    await write(dut, base + 0x04, 1)

    for unused in range(100):
        await ClockCycles(dut.PCLK, 50)
        status = await read(dut, base + 0x08)
        if not (status & 1):
            irqst = await read(dut, base + 0x20)
            assert irqst & 2, "request cleared without transmission success"
            assert not (irqst & 0x20), "unexpected bus error"
            return irqst
    assert False, "transmission did not complete"


def expected_frame(ident, dlc, data0, data1):
    ident &= 0x7FFFFFFF
    if not (ident & (1 << 30)):
        ident &= ~0x3FFFF
    count = 0 if ident & (1 << 29) else min(dlc & 15, 8)
    combined = data0 | (data1 << 32)
    if count == 0:
        combined = 0
    else:
        combined &= (1 << (8 * count)) - 1
    return (ident, dlc & 15, combined & 0xFFFFFFFF, combined >> 32)


async def check_head(dut, base, frame):
    for offset, value in zip((0x40, 0x44, 0x48, 0x4C), frame):
        await check_read(dut, base + offset, value)


@cocotb.test()
async def register_map_and_decode(dut):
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
        for offset, value in defaults.items():
            await check_read(dut, base + offset, value)
        for offset in (0x50, 0x54, 0x80, 0xFC):
            await check_read(dut, base + offset, 0)
    await check_read(dut, 0x200, 0x43414E02)
    await check_read(dut, 0x204, 0)
    await check_read(dut, 0x208, 0)
    await check_read(dut, 0x300, 0)

    rng = Random(1327)
    masks = {
        0x0C: 0x37FFF,
        0x24: 0x3FF,
        0x28: 0xFFFFFFFF,
        0x2C: 0xFFFFFFFF,
        0x30: 0x7FFFFFFF,
        0x34: 0xF,
        0x38: 0xFFFFFFFF,
        0x3C: 0xFFFFFFFF,
    }
    for base in (0, 0x100):
        for offset, mask in masks.items():
            for value in (0xFFFFFFFF, 0, rng.getrandbits(32)):
                alias = 0xABCD0000 | base | offset | 3
                await write(dut, alias, value)
                await check_read(dut, base + offset, value & mask)
                await check_read(dut, 0x76540000 | base | offset | 1,
                                 value & mask)

    # Writes to unimplemented locations and read-only locations have no effect.
    for base in (0, 0x100):
        for offset in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C):
            await write(dut, base + offset, 0xFFFFFFFF)
            await check_read(dut, base + offset, 0)
        await write(dut, base + 0x50, 0xFFFFFFFF)
        await check_read(dut, base + 0x50, 0)
        await check_read(dut, base + 0x04, 0)
    await write(dut, 0x200, 0)
    await write(dut, 0x204, 0xFFFFFFFF)
    await check_read(dut, 0x200, 0x43414E02)
    await check_read(dut, 0x204, 0)
    await write(dut, 0x300, 0xFFFFFFFF)
    await check_read(dut, 0x300, 0)
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def counters_interrupts_and_masks(dut):
    await start(dut)
    await write(dut, 0x24, 0x3FF)
    await write(dut, 0x124, 0)

    old = (0, 0, 0)
    cases = [
        (95, 0), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 0), (0, 0),
        (0, 95), (0, 96), (0, 127), (0, 128),
        (0, 255), (256, 255), (0, 0),
    ]
    for tec, rec in cases:
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x10, 0xFF00FE00 | tec | (rec << 16))
        await ClockCycles(dut.PCLK, 3)
        await check_read(dut, 0x10, tec | (rec << 16))
        ew = int(tec >= 96 or rec >= 96)
        ep = int((tec >= 128 or rec >= 128) and tec < 256)
        bo = int(tec >= 256)
        status = await read(dut, 0x08)
        assert status == (ew << 4) | (ep << 5) | (bo << 6)
        changed = ((ew != old[0]) << 6) | ((ep != old[1]) << 7) | (
            (bo != old[2]) << 8
        )
        await check_read(dut, 0x20, changed)
        await check_read(dut, 0x204, int(changed != 0))
        assert int(dut.IRQ.value) == int(changed != 0)
        old = (ew, ep, bo)

    # Channel requests are independently masked and combined.
    await write(dut, 0x20, 0x3FF)  # AUDIT: ch0 still holds EWI/EPI/BOI from the last loop case (the loop asserted IRQSUM == 1)
    await write(dut, 0x110, 96)
    await ClockCycles(dut.PCLK, 3)
    await check_read(dut, 0x120, 0x40)
    await check_read(dut, 0x204, 0)
    await write(dut, 0x124, 0x40)
    await check_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x10, 96)
    await ClockCycles(dut.PCLK, 3)
    await check_read(dut, 0x204, 3)
    await write(dut, 0x120, 0x40)
    await check_read(dut, 0x204, 1)
    await write(dut, 0x20, 0x40)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def request_abort_and_mode_rules(dut):
    await start(dut, rx=0)
    await write(dut, 0x30, 0x12345678)
    await write(dut, 0x34, 7)
    await write(dut, 0x38, 0x89ABCDEF)
    await write(dut, 0x3C, 0x76543210)
    await write(dut, 0x04, 3)
    await check_read(dut, 0x08, 0)

    await write(dut, 0x0C, FAST_BTR)
    await write(dut, 0x00, 0)
    # LISTEN and LOOPBACK cannot be changed outside reset mode.
    await write(dut, 0x00, 6)
    await check_read(dut, 0x00, 0)
    await write(dut, 0x0C, 0xFFFFFFFF)
    await write(dut, 0x10, 0xFFFFFFFF)
    await check_read(dut, 0x0C, FAST_BTR)
    await check_read(dut, 0x10, 0)

    # The dominant external bus prevents integration from finishing.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 7 == 1
    for offset in (0x30, 0x34, 0x38, 0x3C):
        await write(dut, offset, 0xFFFFFFFF)
    await check_read(dut, 0x30, 0x12345678)
    await check_read(dut, 0x34, 7)
    await check_read(dut, 0x38, 0x89ABCDEF)
    await check_read(dut, 0x3C, 0x76543210)

    await write(dut, 0x04, 2)
    dut.PADDR.value = 0x08
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) & 7 == 5
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) & 7 == 0
    await check_read(dut, 0x20, 4)
    await write(dut, 0x20, 0)
    await check_read(dut, 0x20, 4)
    await write(dut, 0x20, 4)
    await check_read(dut, 0x20, 0)

    await write(dut, 0x00, 1)
    await write(dut, 0x00, 3)
    await write(dut, 0x00, 2)
    await check_read(dut, 0x00, 2)
    await write(dut, 0x04, 1)
    status = await read(dut, 0x08)
    assert not (status & 1)
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def integration_sample_timing(dut):
    await start(dut)
    await write(dut, 0x0C, FAST_BTR)

    # Set up the mode write explicitly, identifying the leaving-reset edge.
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

    # Q=2, TSEG1=4, TSEG2=2: sample points are L+10+14*k.
    for cycle in range(1, 153):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        expected_state = 1 if cycle < 150 else 2
        assert (status >> 8) & 15 == expected_state, (
            "integration state at L+%d was 0x%x" % (cycle, status)
        )
        assert int(dut.can0_tx_o.value) == 1
        await FallingEdge(dut.PCLK)


@cocotb.test()
async def loopback_fifo_filter_and_frames(dut):
    await start(dut)
    await configure_loopback(dut, 0)

    frames = [
        (0x155 << 18, 0, 0xFFFFFFFF, 0xAAAAAAAA),
        ((0x321 << 18) | 0x12345, 3, 0xD4C3B2A1, 0x88776655),
        (0x40000000 | (0x5A5 << 18) | 0x2ABCD,
         8, 0x01234567, 0xFEDCBA98),
        (0x60000000 | (0x123 << 18) | 0x34567,
         7, 0xFFFFFFFF, 0xFFFFFFFF),
        ((0x777 << 18), 15, 0x01020304, 0xA0B0C0D0),
    ]
    expected = [expected_frame(*frame) for frame in frames]

    for index, frame in enumerate(frames):
        irqst = await send_frame(dut, 0, *frame)
        if index < 4:
            assert irqst & 1
            assert not (irqst & 8)
        else:
            assert irqst & 8
            assert not (irqst & 1)
        status = await read(dut, 0x08)
        assert (status >> 12) & 7 == min(index + 1, 4)
        await check_head(dut, 0, expected[0])
        assert int(dut.can0_tx_o.value) == 1

    # Entering reset retains FIFO contents and the transmit buffer.
    await write(dut, 0x00, 5)
    await check_read(dut, 0x00, 5)
    await check_head(dut, 0, expected[0])
    for index in range(4):
        await check_head(dut, 0, expected[index])
        await write(dut, 0x04, 4)
        status = await read(dut, 0x08)
        assert (status >> 12) & 7 == 3 - index
    await check_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    await check_head(dut, 0, (0, 0, 0, 0))

    await write(dut, 0x00, 4)
    irqst = await send_frame(dut, 0, *frames[4])
    assert irqst & 1
    await check_head(dut, 0, expected[4])
    await write(dut, 0x04, 4)

    # Bit 31 participates in filtering even though received identifiers have it clear.
    await write(dut, 0x28, 0x80000000)
    await write(dut, 0x2C, 0)
    irqst = await send_frame(dut, 0, *frames[2])
    assert not (irqst & 1)
    await check_head(dut, 0, (0, 0, 0, 0))

    await write(dut, 0x28, expected[2][0])
    irqst = await send_frame(dut, 0, *frames[2])
    assert irqst & 1
    await check_head(dut, 0, expected[2])
    await write(dut, 0x04, 4)

    await write(dut, 0x28, expected[2][0] ^ 1)
    irqst = await send_frame(dut, 0, *frames[2])
    assert not (irqst & 1)
    await write(dut, 0x2C, 1)
    irqst = await send_frame(dut, 0, *frames[2])
    assert irqst & 1
    await check_head(dut, 0, expected[2])


@cocotb.test()
async def shared_bus_transmission(dut):
    await start(dut)
    for base in (0, 0x100):
        await write(dut, base + 0x0C, FAST_BTR)
        await write(dut, base + 0x2C, 0xFFFFFFFF)
        await write(dut, base + 0x00, 0)
    await ClockCycles(dut.PCLK, 250)

    frame = (0x40000000 | (0x456 << 18) | 0x23456,
             8, 0xA55A1234, 0xF00F9876)
    irqst = await send_frame(dut, 0, *frame)
    assert irqst & 2
    receiver_status = await read(dut, 0x108)
    assert (receiver_status >> 12) & 7 == 1
    await check_head(dut, 0x100, expected_frame(*frame))
    receiver_irq = await read(dut, 0x120)
    assert receiver_irq & 1
    assert not (receiver_irq & 0x20)
    await check_head(dut, 0, (0, 0, 0, 0))
    await check_read(dut, 0x10, 0)
    await check_read(dut, 0x110, 0)

    await write(dut, 0x124, 1)
    await check_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x104, 4)
    await check_head(dut, 0x100, (0, 0, 0, 0))
    # Popping does not clear the receive interrupt.
    await check_read(dut, 0x120, 1)
    await write(dut, 0x120, 1)
    await check_read(dut, 0x204, 0)


@cocotb.test()
async def bus_off_recovery(dut):
    await start(dut)
    await write(dut, 0x0C, FAST_BTR)
    await write(dut, 0x10, 0x00110100)
    await ClockCycles(dut.PCLK, 3)
    status = await read(dut, 0x08)
    assert status & 0x70 == 0x50
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x00, 0)
    status = await read(dut, 0x08)
    assert (status >> 8) & 15 == 9

    await ClockCycles(dut.PCLK, 300)
    recovery = await read(dut, 0x1C)
    assert (recovery >> 8) & 0x7F > 0
    assert recovery & 0xF <= 10
    await check_read(dut, 0x10, 0x00110100)

    # 128 groups of 11 recessive samples, with 14 clocks per bit.
    await ClockCycles(dut.PCLK, 20000)
    await check_read(dut, 0x10, 0)
    await check_read(dut, 0x1C, 0)
    status = await read(dut, 0x08)
    assert (status >> 8) & 15 == 2
    assert status & 0x70 == 0
    irqst = await read(dut, 0x20)
    assert irqst & 0x140 == 0x140
    assert int(dut.can0_tx_o.value) == 1
