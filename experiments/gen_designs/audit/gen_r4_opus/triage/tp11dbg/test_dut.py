import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


CLK_NS = 10

MODE = 0x00
CMD = 0x04
STATUS = 0x08
BTR = 0x0C
ERRCNT = 0x10
ECC = 0x14
ALC = 0x18
RECOV = 0x1C
IRQST = 0x20
IRQEN = 0x24
ACODE = 0x28
AMASK = 0x2C
TXID = 0x30
TXDLC = 0x34
TXDATA0 = 0x38
TXDATA1 = 0x3C
RXID = 0x40
RXDLC = 0x44
RXDATA0 = 0x48
RXDATA1 = 0x4C


async def start(dut):
    dut.PCLK.value = 0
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
    await ReadOnly()


async def read(dut, addr):
    # Reads are combinational even when no APB transfer is selected.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def wait_irq_bits(dut, base, bits, limit=250):
    for unused in range(limit):
        value = await read(dut, base + IRQST)
        if value & bits == bits:
            return value
        await ClockCycles(dut.PCLK, 30)
    assert False, "Timed out waiting for interrupt status bits"


def frame_word(base_id, ext=0, extended=False, remote=False):
    return ((base_id & 0x7FF) << 18) | (ext & 0x3FFFF) | (
        int(remote) << 29
    ) | (int(extended) << 30)


def expected_data(dlc, remote, data0, data1):
    count = 0 if remote else min(dlc, 8)
    data = data0 | (data1 << 32)
    if count == 0:
        data = 0
    elif count < 8:
        data &= (1 << (8 * count)) - 1
    return data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF


async def set_tx(dut, base, ident, dlc, data0, data1):
    await write(dut, base + TXID, ident)
    await write(dut, base + TXDLC, dlc)
    await write(dut, base + TXDATA0, data0)
    await write(dut, base + TXDATA1, data1)


async def transmit(dut, base, ident, dlc, data0, data1):
    await write(dut, base + IRQST, 2)
    await set_tx(dut, base, ident, dlc, data0, data1)
    await write(dut, base + CMD, 1)
    await wait_irq_bits(dut, base, 2)
    assert (await read(dut, base + STATUS)) & 1 == 0


async def check_fifo_head(dut, base, ident, dlc, data0, data1):
    assert await read(dut, base + RXID) == ident
    assert await read(dut, base + RXDLC) == dlc
    assert await read(dut, base + RXDATA0) == data0
    assert await read(dut, base + RXDATA1) == data1


def bits_of(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


def external_frame(ident, dlc, data0, data1, bad_crc=False):
    extended = (ident >> 30) & 1
    remote = (ident >> 29) & 1
    base_id = (ident >> 18) & 0x7FF
    ext = ident & 0x3FFFF

    raw = [0] + bits_of(base_id, 11)
    if extended:
        raw += [1, 1] + bits_of(ext, 18) + [remote, 0, 0]
    else:
        raw += [remote, 0, 0]
    raw += bits_of(dlc, 4)

    count = 0 if remote else min(dlc, 8)
    data = data0 | (data1 << 32)
    for index in range(count):
        raw += bits_of((data >> (8 * index)) & 0xFF, 8)

    crc = 0
    for bit in raw:
        feedback = bit ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if feedback:
            crc ^= 0x4599
    if bad_crc:
        crc ^= 1
    raw += bits_of(crc, 15)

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

    # CRC delimiter, ACK slot, ACK delimiter, EOF, and intermission.
    return stuffed + [1, 1, 1] + [1] * 7 + [1] * 3


async def drive_external_bits(dut, bits, cycles_per_bit):
    await FallingEdge(dut.PCLK)
    for bit in bits:
        dut.can_rx_i.value = bit
        await ClockCycles(dut.PCLK, cycles_per_bit)
        await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1


@cocotb.test()
async def registers_and_decode(dut):
    await start(dut)
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0

    defaults = {
        MODE: 1, CMD: 0, STATUS: 0, BTR: 0x2281,
        ERRCNT: 0, ECC: 0, ALC: 0, RECOV: 0,
        IRQST: 0, IRQEN: 0, ACODE: 0, AMASK: 0,
        TXID: 0, TXDLC: 0, TXDATA0: 0, TXDATA1: 0,
        RXID: 0, RXDLC: 0, RXDATA0: 0, RXDATA1: 0,
    }
    for base in (0, 0x100):
        for offset in defaults:
            assert await read(dut, base + offset) == defaults[offset]
    assert await read(dut, 0x200) == 0x43414E02
    assert await read(dut, 0x204) == 0

    for addr in (0x50, 0xFC, 0x150, 0x208, 0x300, 0xFF00):
        await write(dut, addr, 0xFFFFFFFF)
        assert await read(dut, addr) == 0

    rng = Random(7431)
    masks = {
        BTR: 0x37FFF,
        IRQEN: 0x3FF,
        ACODE: 0xFFFFFFFF,
        AMASK: 0xFFFFFFFF,
        TXID: 0x7FFFFFFF,
        TXDLC: 0xF,
        TXDATA0: 0xFFFFFFFF,
        TXDATA1: 0xFFFFFFFF,
    }
    for base in (0, 0x100):
        for offset in masks:
            for unused in range(3):
                value = rng.getrandbits(32)
                await write(dut, base + offset, value)
                assert await read(dut, base + offset) == value & masks[offset]
                alias = 0xA5A50000 | (base + offset) | 3
                assert await read(dut, alias) == value & masks[offset]

    # Read-only and write-only registers.
    await write(dut, 0x200, 0)
    await write(dut, 0x204, 0xFFFFFFFF)
    assert await read(dut, 0x200) == 0x43414E02
    assert await read(dut, 0x204) == 0
    for offset in (STATUS, ECC, ALC, RECOV, RXID, RXDLC, RXDATA0, RXDATA1):
        await write(dut, offset, 0xFFFFFFFF)
    assert await read(dut, STATUS) == 0
    assert await read(dut, RXID) == 0
    await write(dut, CMD, 1)
    assert await read(dut, CMD) == 0
    assert (await read(dut, STATUS)) & 1 == 0

    # LISTEN and LOOPBACK are writable only when RESET was already set.
    await write(dut, MODE, 7)
    assert await read(dut, MODE) == 7
    await write(dut, MODE, 0)
    assert await read(dut, MODE) == 6
    old_btr = await read(dut, BTR)
    await write(dut, BTR, 0)
    assert await read(dut, BTR) == old_btr
    await write(dut, ERRCNT, 0x00FF01FF)
    assert await read(dut, ERRCNT) == 0
    await write(dut, MODE, 1)
    assert await read(dut, MODE) == 7
    await write(dut, MODE, 1)
    assert await read(dut, MODE) == 1
    await write(dut, BTR, 0xFFFFFFFF)
    assert await read(dut, BTR) == 0x37FFF


@cocotb.test()
async def error_status_and_interrupts(dut):
    await start(dut)
    await write(dut, IRQEN, 0x1C0)
    await write(dut, 0x100 + IRQEN, 0x1C0)

    previous = 0
    for tec, rec in (
        (95, 0), (96, 0), (127, 0), (128, 0), (255, 0),
        (256, 0), (511, 255), (0, 127), (0, 128),
        (0, 96), (0, 95), (0, 0),
    ):
        await write(dut, IRQST, 0x3FF)
        await write(dut, ERRCNT, (rec << 16) | tec | 0x0000FE00)
        await ClockCycles(dut.PCLK, 2)
        value = await read(dut, ERRCNT)
        assert value == (rec << 16) | tec
        status = await read(dut, STATUS)
        flags = (
            (int(tec >= 96 or rec >= 96) << 4)
            | (int((tec >= 128 or rec >= 128) and tec < 256) << 5)
            | (int(tec >= 256) << 6)
        )
        assert status == flags
        changed = ((previous ^ flags) << 2) & 0x1C0
        assert await read(dut, IRQST) == changed
        assert await read(dut, 0x204) == int(changed != 0)
        assert int(dut.IRQ.value) == int(changed != 0)
        previous = flags

    # Interrupt requests are independently masked and summarized.
    await write(dut, IRQST, 0x3FF)
    await write(dut, 0x100 + ERRCNT, 96)
    await ClockCycles(dut.PCLK, 2)
    assert await read(dut, 0x100 + IRQST) == 0x40
    assert await read(dut, 0x204) == 2
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x100 + IRQEN, 0)
    assert await read(dut, 0x100 + IRQST) == 0x40
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x100 + IRQEN, 0x40)
    assert await read(dut, 0x204) == 2
    await write(dut, 0x100 + IRQST, 0)
    assert await read(dut, 0x100 + IRQST) == 0x40
    await write(dut, 0x100 + IRQST, 0x40)
    assert await read(dut, 0x204) == 0


@cocotb.test()
async def pending_request_and_abort(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await write(dut, BTR, 0x1243)
    await set_tx(dut, 0, 0x12345678, 7, 0x11223344, 0x55667788)
    await write(dut, MODE, 0)
    # The dominant bus prevents integration, so the request cannot start.
    await write(dut, CMD, 3)
    status = await read(dut, STATUS)
    assert status & 7 == 1
    await set_tx(dut, 0, 0, 0, 0, 0)
    assert await read(dut, TXID) == 0x12345678
    assert await read(dut, TXDLC) == 7
    assert await read(dut, TXDATA0) == 0x11223344
    assert await read(dut, TXDATA1) == 0x55667788
    await write(dut, CMD, 2)
    await ClockCycles(dut.PCLK, 2)
    assert (await read(dut, STATUS)) & 7 == 0
    assert (await read(dut, IRQST)) & 4 == 4
    await write(dut, IRQST, 4)
    await write(dut, CMD, 2)
    await ClockCycles(dut.PCLK, 2)
    assert (await read(dut, IRQST)) & 4 == 0
    await write(dut, TXDLC, 0xE)
    assert await read(dut, TXDLC) == 0xE


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await write(dut, BTR, 0x1241)
    await write(dut, AMASK, 0xFFFFFFFF)
    await write(dut, IRQEN, 0xB)
    await write(dut, MODE, 5)
    await write(dut, MODE, 4)
    await ClockCycles(dut.PCLK, 220)
    assert ((await read(dut, STATUS)) >> 8) & 0xF == 2
    assert int(dut.can0_tx_o.value) == 1

    frames = [
        (frame_word(0x000), 0, 0xFFFFFFFF, 0xFFFFFFFF),
        (frame_word(0x7FF), 3, 0x98765432, 0x12345678),
        (frame_word(0x123, 0x23456, True), 8, 0x01234567, 0x89ABCDEF),
        (frame_word(0x456, 0x13579, True, True), 15, 0xFFFFFFFF, 0xFFFFFFFF),
        (frame_word(0x2AA), 9, 0xAA55CC33, 0xC33C6996),
    ]
    expected = []
    for ident, dlc, data0, data1 in frames:
        await transmit(dut, 0, ident, dlc, data0, data1)
        assert int(dut.can0_tx_o.value) == 1
        expected.append((ident, dlc) + expected_data(dlc, (ident >> 29) & 1, data0, data1))
    status = await read(dut, STATUS)
    assert (status >> 12) & 7 == 4
    irq = await read(dut, IRQST)
    assert irq & 0xB == 0xB
    assert irq & 0x30 == 0
    assert await read(dut, 0x204) == 1
    assert int(dut.IRQ.value) == 1

    for index in range(4):
        await check_fifo_head(dut, 0, *expected[index])
        await write(dut, CMD, 4)
        assert ((await read(dut, STATUS)) >> 12) & 7 == 3 - index
    await check_fifo_head(dut, 0, 0, 0, 0, 0)
    await write(dut, CMD, 4)
    assert ((await read(dut, STATUS)) >> 12) & 7 == 0

    # A rejected frame still transmits successfully but is not stored.
    await write(dut, IRQST, 0x3FF)
    await write(dut, AMASK, 0)
    await write(dut, ACODE, 0xFFFFFFFF)
    await transmit(dut, 0, frame_word(0x321), 2, 0x12345678, 0)
    assert ((await read(dut, STATUS)) >> 12) & 7 == 0
    assert (await read(dut, IRQST)) & 3 == 2

    # FIFO content survives a software reset-mode transition.
    await write(dut, AMASK, 0xFFFFFFFF)
    ident = frame_word(0x512)
    await transmit(dut, 0, ident, 1, 0xDEADBEEF, 0)
    await write(dut, MODE, 1)
    assert ((await read(dut, STATUS)) >> 12) & 7 == 1
    await check_fifo_head(dut, 0, ident, 1, 0xEF, 0)
    await write(dut, CMD, 4)
    await check_fifo_head(dut, 0, 0, 0, 0, 0)


@cocotb.test()
async def two_channels_exchange(dut):
    await start(dut)
    for base in (0, 0x100):
        await write(dut, base + BTR, 0x1241)
        await write(dut, base + AMASK, 0xFFFFFFFF)
    await write(dut, ERRCNT, 5)
    await write(dut, 0x100 + ERRCNT, 7 << 16)
    await write(dut, MODE, 0)
    await write(dut, 0x100 + MODE, 0)
    await ClockCycles(dut.PCLK, 250)

    ident = frame_word(0x2D3, 0x2ABCD, True)
    await transmit(dut, 0, ident, 6, 0x10203040, 0xA0B0C0D0)
    assert await read(dut, ERRCNT) == 4
    assert await read(dut, 0x100 + ERRCNT) == 6 << 16
    assert ((await read(dut, STATUS)) >> 12) & 7 == 0
    assert ((await read(dut, 0x100 + STATUS)) >> 12) & 7 == 1
    await check_fifo_head(dut, 0x100, ident, 6, 0x10203040, 0x0000C0D0)
    assert (await read(dut, 0x100 + IRQST)) & 1 == 1
    assert (await read(dut, IRQST)) & 0x30 == 0
    assert (await read(dut, 0x100 + IRQST)) & 0x30 == 0

    await write(dut, 0x100 + CMD, 4)
    ident2 = frame_word(0x6A5, remote=True)
    await transmit(dut, 0x100, ident2, 12, 0xFFFFFFFF, 0xFFFFFFFF)
    assert ((await read(dut, STATUS)) >> 12) & 7 == 1
    await check_fifo_head(dut, 0, ident2, 12, 0, 0)


@cocotb.test()
async def external_frames_and_crc_error_in_listen_mode(dut):
    await start(dut)
    # Q=4, PROP=2, PS1=2, PS2=2: 28 PCLK cycles per bit.
    await write(dut, BTR, 0x1243)
    await write(dut, AMASK, 0xFFFFFFFF)
    await write(dut, MODE, 3)
    await write(dut, MODE, 2)
    await ClockCycles(dut.PCLK, 450)
    assert ((await read(dut, STATUS)) >> 8) & 0xF == 2

    frames = [
        (frame_word(0x000), 2, 0x0000FF00, 0),
        (frame_word(0x5A3, 0x31234, True), 5, 0xC35A00FF, 0x89ABCDEF),
        (frame_word(0x7FF, remote=True), 15, 0xFFFFFFFF, 0xFFFFFFFF),
    ]
    for ident, dlc, data0, data1 in frames:
        bits = external_frame(ident, dlc, data0, data1)
        await drive_external_bits(dut, bits, 28)
        await ClockCycles(dut.PCLK, 100)
        assert int(dut.can0_tx_o.value) == 1

    assert ((await read(dut, STATUS)) >> 12) & 7 == 3
    assert (await read(dut, IRQST)) & 0x21 == 1
    for ident, dlc, data0, data1 in frames:
        d0, d1 = expected_data(dlc, (ident >> 29) & 1, data0, data1)
        await check_fifo_head(dut, 0, ident, dlc, d0, d1)
        await write(dut, CMD, 4)

    await write(dut, IRQST, 0x3FF)
    bad = external_frame(frame_word(0x345), 3, 0x12345678, 0, bad_crc=True)
    async def mon():
        seq = []
        for i in range(84 * 28):
            await RisingEdge(dut.PCLK)
            if int(dut.u_ch0.u_btl.sp.value):
                seq.append("%d:%d" % (int(dut.u_ch0.state.value), int(dut.u_ch0.b.value)))
        cocotb.log.info("DBG sp " + " ".join(seq))
    cocotb.start_soon(mon())
    await drive_external_bits(dut, bad + [1] * 12, 28)
    await ClockCycles(dut.PCLK, 100)
    assert ((await read(dut, STATUS)) >> 12) & 7 == 0
    assert (await read(dut, IRQST)) & 0x21 == 0x20
    assert await read(dut, ECC) == 5
    assert await read(dut, ERRCNT) == 0
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def asynchronous_reset_restores_outputs_and_registers(dut):
    await start(dut)
    await write(dut, ACODE, 0x12345678)
    await write(dut, IRQEN, 0x3FF)
    await write(dut, ERRCNT, 128)
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.IRQ.value) == 1

    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = MODE
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await read(dut, ACODE) == 0
    assert await read(dut, IRQEN) == 0
    assert await read(dut, ERRCNT) == 0
    assert await read(dut, IRQST) == 0
    assert await read(dut, BTR) == 0x2281
