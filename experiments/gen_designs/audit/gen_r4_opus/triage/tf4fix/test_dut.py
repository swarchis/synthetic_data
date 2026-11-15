import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CLK_NS = 10
FAST_BTR = 0x1241


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    for _ in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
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
        f"address {addr:#x}: got {actual:#x}, expected {expected:#x}"
    )


async def wait_request_clear(dut, base, limit=2500):
    for _ in range(limit):
        status = await read(dut, base + 0x08)
        if not (status & 1):
            return
    assert False, "transmit request did not complete"


async def configure_loopback(dut, base, listen=False):
    await write(dut, base + 0x0C, FAST_BTR)
    await write(dut, base + 0x2C, 0xFFFFFFFF)
    await write(dut, base + 0x00, 7 if listen else 5)
    await write(dut, base + 0x00, 6 if listen else 4)  # AUDIT: spec 364, a write with RESET=1 before loads LISTEN/LOOPBACK


async def transmit(dut, base, ident, dlc, data0, data1):
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)
    await write(dut, base + 0x04, 1)
    await wait_request_clear(dut, base)


def received_frame(ident, dlc, data0, data1):
    if ident & (1 << 30):
        rid = ident & 0x7FFFFFFF
    else:
        rid = ident & ((0x7FF << 18) | (1 << 29))
    n = 0 if ident & (1 << 29) else min(dlc, 8)
    data = data0 | (data1 << 32)
    if n == 0:
        data = 0
    else:
        data &= (1 << (8 * n)) - 1
    return rid, dlc, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF


async def check_fifo_head(dut, base, frame):
    for offset, expected in zip((0x40, 0x44, 0x48, 0x4C), frame):
        await check_read(dut, base + offset, expected)


async def check_count(dut, base, count):
    status = await read(dut, base + 0x08)
    assert (status >> 12) & 7 == count, f"RX count: {status:#x}"


@cocotb.test()
async def registers_and_apb(dut):
    await start(dut)

    resets = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0C: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4C: 0,
    }
    for base in (0, 0x100):
        for offset, expected in resets.items():
            await check_read(dut, base + offset, expected)
    await check_read(dut, 0x200, 0x43414E02)
    await check_read(dut, 0x204, 0)
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    for addr in (0x50, 0xFC, 0x150, 0x208, 0x300, 0xFF00):
        await check_read(dut, addr, 0)
        await write(dut, addr, 0xFFFFFFFF)
        await check_read(dut, addr, 0)

    writable = (
        (0x0C, 0x00037FFF),
        (0x10, 0x00FF01FF),
        (0x24, 0x000003FF),
        (0x28, 0xFFFFFFFF),
        (0x2C, 0xFFFFFFFF),
        (0x30, 0x7FFFFFFF),
        (0x34, 0x0000000F),
        (0x38, 0xFFFFFFFF),
        (0x3C, 0xFFFFFFFF),
    )
    for base in (0, 0x100):
        for offset, mask in writable:
            await write(dut, base + offset, 0xFFFFFFFF)
            await check_read(dut, base + offset, mask)
            await write(dut, base + offset, 0xA5963C69)
            await check_read(dut, base + offset, 0xA5963C69 & mask)

    await write(dut, 0xFFFF012B, 0x13579BDF)
    await check_read(dut, 0x128, 0x13579BDF)
    await check_read(dut, 0xABCD0129, 0x13579BDF)
    await check_read(dut, 0x28, 0xA5963C69)
    await write(dut, 0x200, 0)
    await write(dut, 0x204, 0xFFFFFFFF)
    await check_read(dut, 0x200, 0x43414E02)

    # A write requires all three APB control signals.
    for sel, enable, wr in ((0, 1, 1), (1, 0, 1), (1, 1, 0)):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = wr
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        await check_read(dut, 0x28, 0xA5963C69)

    # Reset mode permits changing all mode bits; outside reset only bit 0 changes.
    await write(dut, 0x00, 7)
    await check_read(dut, 0x00, 7)
    await write(dut, 0x00, 0)
    await check_read(dut, 0x00, 0)  # AUDIT: spec 364
    await write(dut, 0x00, 0)
    await check_read(dut, 0x00, 0)  # AUDIT: spec 364
    old_btr = await read(dut, 0x0C)
    old_err = await read(dut, 0x10)
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0)
    await check_read(dut, 0x0C, old_btr)
    await check_read(dut, 0x10, old_err)
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 1)  # AUDIT: spec 364
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 1)


@cocotb.test()
async def error_status_and_interrupts(dut):
    await start(dut)
    await write(dut, 0x24, 0x1C0)
    await write(dut, 0x124, 0x1C0)

    previous = 0
    cases = (
        (95, 0), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 0), (0, 0),
        (0, 95), (0, 96), (0, 127), (0, 128),
        (0, 255), (256, 255), (0, 0),
    )
    for tec, rec in cases:
        await write(dut, 0x10, tec | (rec << 16))
        await check_read(dut, 0x10, tec | (rec << 16))
        flags = ((tec >= 96 or rec >= 96)
                 | (((tec >= 128 or rec >= 128) and tec < 256) << 1)
                 | ((tec >= 256) << 2))
        status = await read(dut, 0x08)
        assert ((status >> 4) & 7) == flags
        changed = (flags ^ previous) << 6
        await check_read(dut, 0x20, changed)
        await check_read(dut, 0x204, 1 if changed else 0)
        assert int(dut.IRQ.value) == (1 if changed else 0)
        await write(dut, 0x20, changed)
        await check_read(dut, 0x20, 0)
        previous = flags

    await write(dut, 0x110, 128 << 16)
    await check_read(dut, 0x120, 0xC0)
    await check_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x124, 0)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    await check_read(dut, 0x120, 0xC0)
    await write(dut, 0x120, 0x40)
    await check_read(dut, 0x120, 0x80)
    await write(dut, 0x120, 0)
    await check_read(dut, 0x120, 0x80)
    await write(dut, 0x120, 0xFFFFFFFF)
    await check_read(dut, 0x120, 0)


@cocotb.test()
async def integration_and_abort(dut):
    await start(dut)
    await write(dut, 0x0C, FAST_BTR)
    await write(dut, 0x00, 0)

    # The write helper returns at the falling edge after edge L.
    # With Q=2, TSEG1=4 and TSEG2=2, sample points are
    # L+10, L+24, ..., L+150.
    dut.PADDR.value = 0x08
    for cycle in range(1, 161):
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        state = (status >> 8) & 15
        assert state == (1 if cycle < 150 else 2), (
            f"integration cycle {cycle}: status {status:#x}"
        )

    await write(dut, 0x00, 1)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    for _ in range(5):
        await RisingEdge(dut.PCLK)
    await write(dut, 0x00, 0)
    await write(dut, 0x30, 0x1234567)
    await write(dut, 0x34, 5)
    await write(dut, 0x38, 0x11223344)
    await write(dut, 0x3C, 0x55667788)

    # Both commands together set the request but do not abort it.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 7 == 1
    await write(dut, 0x30, 0x7654321)
    await write(dut, 0x34, 9)
    await write(dut, 0x38, 0)
    await write(dut, 0x3C, 0)
    await check_read(dut, 0x30, 0x1234567)
    await check_read(dut, 0x34, 5)
    await check_read(dut, 0x38, 0x11223344)
    await check_read(dut, 0x3C, 0x55667788)

    await write(dut, 0x04, 2)
    await check_read(dut, 0x08, 0x100)
    await check_read(dut, 0x20, 4)
    await write(dut, 0x20, 4)
    await write(dut, 0x04, 2)
    await check_read(dut, 0x20, 0)
    await write(dut, 0x30, 0x7654321)
    await check_read(dut, 0x30, 0x7654321)

    # Listen-only ignores transmit requests.
    await write(dut, 0x00, 1)
    await write(dut, 0x00, 3)
    await write(dut, 0x00, 2)  # AUDIT: spec 364
    await write(dut, 0x04, 1)
    status = await read(dut, 0x08)
    assert status & 1 == 0
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def loopback_fifo_filter_and_interrupts(dut):
    await start(dut)
    # LISTEN has no effect in loopback mode.
    await configure_loopback(dut, 0, listen=True)
    await write(dut, 0x24, 0x3FF)

    frames = (
        ((0x123 << 18) | 0x2AAAA, 3, 0x78563412, 0xF0DEBC9A),
        ((1 << 30) | 0x15512345, 8, 0x01234567, 0x89ABCDEF),
        ((1 << 29) | (0x7FF << 18), 7, 0xFFFFFFFF, 0xFFFFFFFF),
        ((1 << 30) | 0x01234567, 15, 0xA55A00FF, 0x12345678),
    )
    expected = [received_frame(*frame) for frame in frames]

    for index, frame in enumerate(frames):
        await transmit(dut, 0, *frame)
        await check_count(dut, 0, index + 1)
        await check_fifo_head(dut, 0, expected[0])
        assert int(dut.can0_tx_o.value) == 1
    await check_read(dut, 0x20, 3)
    await check_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1

    # Full FIFO discards the next accepted frame and sets DOI, not RXI.
    await write(dut, 0x20, 0x3FF)
    extra = ((0x321 << 18), 1, 0xDEADBEEF, 0xCAFEBABE)
    await transmit(dut, 0, *extra)
    await check_count(dut, 0, 4)
    await check_fifo_head(dut, 0, expected[0])
    await check_read(dut, 0x20, 0x0A)

    for index in range(4):
        await check_fifo_head(dut, 0, expected[index])
        await write(dut, 0x04, 4)
        await check_count(dut, 0, 3 - index)
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    await check_count(dut, 0, 0)

    # A filter rejection does not set RXI or populate the FIFO.
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x28, 0x80000000)
    await write(dut, 0x2C, 0)
    await transmit(dut, 0, *extra)
    await check_count(dut, 0, 0)
    await check_read(dut, 0x20, 2)

    # Mask bit 31 and all identifier bits; the same frame is now accepted.
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x2C, 0xFFFFFFFF)
    await transmit(dut, 0, *extra)
    await check_count(dut, 0, 1)
    await check_fifo_head(dut, 0, received_frame(*extra))
    await check_read(dut, 0x20, 3)

    # Entering channel reset preserves the FIFO and interrupt registers.
    await write(dut, 0x00, 1)
    await check_count(dut, 0, 1)
    await check_fifo_head(dut, 0, received_frame(*extra))
    await check_read(dut, 0x20, 3)
    await write(dut, 0x04, 4)
    await check_count(dut, 0, 0)
    await write(dut, 0x20, 0x3FF)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
