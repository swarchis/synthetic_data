import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer


CLK_NS = 10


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
    for _ in range(3):
        await RisingEdge(dut.PCLK)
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


async def read(dut, addr, sel=0, enable=0, wr=0):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = wr
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    return value


async def expect_read(dut, addr, expected):
    value = await read(dut, addr)
    assert value == expected, (
        "address %08x: got %08x expected %08x" % (addr, value, expected)
    )


async def wait_tx_done(dut, base):
    for _n in range(6000):
        if (await read(dut, base + 0x20)) & 2:
            cocotb.log.info("AUDIT polls %d (original limit 1200)" % _n)
            return
    assert False, "transmission did not complete"


async def send_frame(dut, base, ident, dlc, data0, data1):
    await write(dut, base + 0x20, 2)
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)
    await write(dut, base + 0x04, 1)
    await wait_tx_done(dut, base)


def received_frame(ident, dlc, data0, data1):
    if ident & (1 << 30):
        rxid = ident & 0x7FFFFFFF
    else:
        rxid = ident & ((0x7FF << 18) | (1 << 29))
    length = 0 if ident & (1 << 29) else min(dlc, 8)
    data = data0 | (data1 << 32)
    if length == 0:
        data = 0
    else:
        data &= (1 << (8 * length)) - 1
    return (rxid, dlc, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF)


async def check_fifo_head(dut, base, frame):
    for offset, value in zip((0x40, 0x44, 0x48, 0x4C), frame):
        await expect_read(dut, base + offset, value)


@cocotb.test()
async def reset_and_register_map(dut):
    await start(dut)
    reset_values = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0C: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4C: 0,
    }
    for base in (0, 0x100):
        for offset, value in reset_values.items():
            await expect_read(dut, base + offset, value)
        for offset in (0x50, 0x54, 0x80, 0xFC):
            await expect_read(dut, base + offset, 0)
    await expect_read(dut, 0x200, 0x43414E02)
    await expect_read(dut, 0x204, 0)
    await expect_read(dut, 0x208, 0)
    await expect_read(dut, 0x300, 0)
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    masks = {
        0x0C: 0x00037FFF,
        0x10: 0x00FF01FF,
        0x24: 0x000003FF,
        0x28: 0xFFFFFFFF,
        0x2C: 0xFFFFFFFF,
        0x30: 0x7FFFFFFF,
        0x34: 0x0000000F,
        0x38: 0xFFFFFFFF,
        0x3C: 0xFFFFFFFF,
    }
    for base in (0, 0x100):
        for offset, mask in masks.items():
            await write(dut, base + offset, 0xFFFFFFFF)
            await expect_read(dut, base + offset, mask)
            await write(dut, base + offset, 0xA5963C5A)
            await expect_read(dut, base + offset, 0xA5963C5A & mask)

    # Upper address bits and the two low bits do not participate in decode.
    await write(dut, 0xABCD012B, 0x13579BDF)
    for alias in (0x128, 0x129, 0x12A, 0x12B, 0xFFFF0128):
        await expect_read(dut, alias, 0x13579BDF)
    await expect_read(dut, 0x28, 0xA5963C5A)

    # Reads are combinational, including outside an APB read transfer.
    for sel, enable, wr in ((0, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 1)):
        assert await read(dut, 0x200, sel, enable, wr) == 0x43414E02

    # Writes require all three access qualifiers.
    await write(dut, 0x28, 0x12345678)
    for sel, enable, wr in ((0, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 0)):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0xDEADBEEF
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = wr
        await RisingEdge(dut.PCLK)
    await expect_read(dut, 0x28, 0x12345678)

    # Writes to read-only, write-only and unmapped locations do not alter
    # unrelated registers.
    for addr in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C,
                 0x50, 0x200, 0x204, 0x208, 0x300):
        await write(dut, addr, 0xFFFFFFFF)
    await expect_read(dut, 0x200, 0x43414E02)
    await expect_read(dut, 0x28, 0x12345678)
    await expect_read(dut, 0x40, 0)


@cocotb.test()
async def modes_counter_thresholds_and_interrupts(dut):
    await start(dut)

    # Status flags are combinational from the counters. Their transition
    # interrupts are registered one edge after the counter write.
    cases = (
        (95, 0, 0),
        (96, 0, 0x10),
        (127, 0, 0x10),
        (128, 0, 0x30),
        (255, 0, 0x30),
        (256, 0, 0x50),
        (511, 255, 0x50),
        (0, 128, 0x30),
        (0, 96, 0x10),
        (0, 95, 0),
    )
    previous = 0
    for tec, rec, flags in cases:
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x10, tec | (rec << 16))
        await expect_read(dut, 0x10, tec | (rec << 16))
        status = await read(dut, 0x08)
        assert status == flags
        changed = flags ^ previous
        expected_irq = ((changed & 0x10) << 2) | ((changed & 0x20) << 2) | ((changed & 0x40) << 2)
        await expect_read(dut, 0x20, expected_irq)
        previous = flags

    # Masking and W1C are independent on the two channels.
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x120, 0x3FF)
    await write(dut, 0x10, 96)
    await write(dut, 0x110, 128)
    await expect_read(dut, 0x20, 0x40)
    await expect_read(dut, 0x120, 0xC0)
    await expect_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x24, 0x40)
    await expect_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x124, 0x80)
    await expect_read(dut, 0x204, 3)
    await write(dut, 0x20, 0)
    await expect_read(dut, 0x20, 0x40)
    await write(dut, 0x20, 0x40)
    await expect_read(dut, 0x204, 2)
    await write(dut, 0x120, 0x80)
    await expect_read(dut, 0x120, 0x40)
    await expect_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0

    # LISTEN and LOOPBACK only load when the old RESET bit is 1.
    await write(dut, 0x00, 7)
    await expect_read(dut, 0x00, 7)
    await write(dut, 0x00, 0)
    await expect_read(dut, 0x00, 0)
    await write(dut, 0x00, 6)
    await expect_read(dut, 0x00, 0)
    old_btr = await read(dut, 0x0C)
    old_err = await read(dut, 0x10)
    await write(dut, 0x0C, 0x12345)
    await write(dut, 0x10, 0x123456)
    await expect_read(dut, 0x0C, old_btr)
    await expect_read(dut, 0x10, old_err)
    await write(dut, 0x00, 7)
    await expect_read(dut, 0x00, 1)
    await write(dut, 0x00, 7)
    await expect_read(dut, 0x00, 7)
    await write(dut, 0x00, 6)
    await expect_read(dut, 0x00, 6)
    await write(dut, 0x04, 1)
    # Loopback takes precedence over LISTEN, so TXREQ is allowed.


@cocotb.test()
async def integration_timing(dut):
    await start(dut)
    # Q=2, TSEG1=4, TSEG2=2: samples at L+10, L+24, ...
    await write(dut, 0x0C, 0x1241)
    await write(dut, 0x00, 0)
    # write() returns on the falling edge immediately after L.
    dut.PADDR.value = 0x08
    for cycle in range(1, 156):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        state = (status >> 8) & 15
        expected = 1 if cycle < 150 else 2
        assert state == expected, "integration cycle %d: state %d" % (cycle, state)
        assert int(dut.can0_tx_o.value) == 1
    await expect_read(dut, 0x1C, 0)


@cocotb.test()
async def request_abort_and_buffer_lock(dut):
    # A dominant external bus prevents integration, keeping TXBUSY low.
    await start(dut, rx=0)
    await write(dut, 0x30, 0x12345678)
    await write(dut, 0x34, 9)
    await write(dut, 0x38, 0xAABBCCDD)
    await write(dut, 0x3C, 0x11223344)
    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08)) & 1 == 0

    await write(dut, 0x00, 0)
    # Simultaneous TXREQ and ABORT, with old TXREQ=0, only sets TXREQ.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 7 == 1
    for offset in (0x30, 0x34, 0x38, 0x3C):
        await write(dut, offset, 0xFFFFFFFF)
    await expect_read(dut, 0x30, 0x12345678)
    await expect_read(dut, 0x34, 9)
    await expect_read(dut, 0x38, 0xAABBCCDD)
    await expect_read(dut, 0x3C, 0x11223344)

    await write(dut, 0x24, 4)
    await write(dut, 0x04, 2)
    status = await read(dut, 0x08)
    assert status & 7 == 0
    await expect_read(dut, 0x20, 4)
    await expect_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x20, 4)
    await expect_read(dut, 0x20, 0)
    await expect_read(dut, 0x204, 0)
    await write(dut, 0x30, 0x76543210)
    await expect_read(dut, 0x30, 0x76543210)

    # Entering reset clears a pending request, but retains the buffer.
    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08)) & 1
    await write(dut, 0x00, 1)
    await expect_read(dut, 0x08, 0)
    await expect_read(dut, 0x30, 0x76543210)

    # Listen-only rejects requests.
    await write(dut, 0x00, 3)
    await write(dut, 0x00, 2)
    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08)) & 1 == 0
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut)
    base = 0
    await write(dut, base + 0x0C, 0x1241)
    await write(dut, base + 0x2C, 0xFFFFFFFF)
    await write(dut, base + 0x24, 0x00B)
    await write(dut, base + 0x00, 5)
    await write(dut, base + 0x00, 4)

    frames = (
        ((0x123 << 18), 0, 0xFFEEDDCC, 0xBBAA9988),
        ((0x456 << 18), 3, 0x12345678, 0x9ABCDEF0),
        (0x40000000 | 0x1234567, 8, 0x03020100, 0x07060504),
        (0x60000000 | 0x1ABCDEFA, 7, 0xDEADBEEF, 0x12345678),
        ((0x7FF << 18), 15, 0xFFFFFFFF, 0x00000000),
    )
    expected = []
    for index, frame in enumerate(frames):
        await send_frame(dut, base, *frame)
        assert int(dut.can0_tx_o.value) == 1
        status = await read(dut, base + 0x08)
        assert (status & 1) == 0
        assert ((status >> 12) & 7) == min(index + 1, 4)
        if index < 4:
            expected.append(received_frame(*frame))
        await check_fifo_head(dut, base, expected[0])

    irqst = await read(dut, base + 0x20)
    assert irqst & 0x0B == 0x0B
    await expect_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1

    # FIFO survives entry to reset mode.
    await write(dut, base + 0x00, 1)
    for count, frame in zip((4, 3, 2, 1), expected):
        status = await read(dut, base + 0x08)
        assert ((status >> 12) & 7) == count
        await check_fifo_head(dut, base, frame)
        await write(dut, base + 0x04, 4)
    await check_fifo_head(dut, base, (0, 0, 0, 0))
    assert ((await read(dut, base + 0x08)) >> 12) & 7 == 0
    await write(dut, base + 0x04, 4)
    await check_fifo_head(dut, base, (0, 0, 0, 0))
    await write(dut, base + 0x20, 0x3FF)
    await expect_read(dut, base + 0x20, 0)
    await expect_read(dut, 0x204, 0)

    # Exact-match filter rejects one identifier and accepts another.
    wanted = 0x40000000 | 0x1234567
    await write(dut, base + 0x28, wanted)
    await write(dut, base + 0x2C, 0)
    await write(dut, base + 0x00, 5)
    await write(dut, base + 0x00, 4)
    rejected = (wanted ^ 1, 2, 0xAABBCCDD, 0)
    accepted = (wanted, 2, 0xAABBCCDD, 0)
    await send_frame(dut, base, *rejected)
    assert ((await read(dut, base + 0x08)) >> 12) & 7 == 0
    assert (await read(dut, base + 0x20)) & 1 == 0
    await send_frame(dut, base, *accepted)
    assert ((await read(dut, base + 0x08)) >> 12) & 7 == 1
    await check_fifo_head(dut, base, received_frame(*accepted))


@cocotb.test()
async def second_channel_loopback_and_isolation(dut):
    await start(dut, rx=0)
    base = 0x100
    await write(dut, base + 0x0C, 0x1241)
    await write(dut, base + 0x2C, 0xFFFFFFFF)
    await write(dut, base + 0x24, 3)
    # LISTEN has no effect in loopback mode; external dominant is ignored.
    await write(dut, base + 0x00, 7)
    await write(dut, base + 0x00, 6)
    frame = (0x40000000 | 0x15555555, 9, 0xA55A00FF, 0x01234567)
    await send_frame(dut, base, *frame)
    await check_fifo_head(dut, base, received_frame(*frame))
    assert ((await read(dut, base + 0x08)) >> 12) & 7 == 1
    await expect_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    await expect_read(dut, 0x40, 0)
    await expect_read(dut, 0x20, 0)
    await write(dut, base + 0x04, 4)
    await check_fifo_head(dut, base, (0, 0, 0, 0))
    await write(dut, base + 0x20, 3)
    await expect_read(dut, 0x204, 0)


@cocotb.test()
async def asynchronous_reset(dut):
    await start(dut)
    await write(dut, 0x28, 0xDEADBEEF)
    await write(dut, 0x124, 0x3FF)
    await write(dut, 0x110, 128)
    await expect_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1

    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x28
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.PREADY.value) == 1

    # Reset holds registers at their reset values even during APB writes.
    await write(dut, 0x28, 0xFFFFFFFF)
    await expect_read(dut, 0x28, 0)
    await expect_read(dut, 0x00, 1)
    await expect_read(dut, 0x100, 1)
    await expect_read(dut, 0x110, 0)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await expect_read(dut, 0x28, 0)
