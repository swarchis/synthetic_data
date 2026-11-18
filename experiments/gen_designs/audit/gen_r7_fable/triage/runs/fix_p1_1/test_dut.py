import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly

CMD = 0x00
STATUS = 0x04
CFG = 0x08
IFLAG = 0x0C
IEN = 0x10
DIVSTD = 0x14
DIVOD = 0x18
FILT = 0x1C
TMO = 0x20
BLEN = 0x24
FCTRL = 0x28
TXDATA = 0x2C
RXDATA = 0x30
RSR = 0x34
CRC = 0x38
ID = 0x3C


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
    await RisingEdge(dut.PCLK)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def step(dut, addr=STATUS, access=0, write=0, data=0, wire=1):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PSEL.value = access
    dut.PENABLE.value = access
    dut.PWRITE.value = write
    dut.PWDATA.value = data
    dut.ow_i.value = wire
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def wr(dut, addr, data, wire=1):
    return await step(dut, addr, 1, 1, data, wire)


async def peek(dut, addr, wire=1):
    return await step(dut, addr, 0, 0, 0, wire)


async def cfg(dut, value):
    await wr(dut, CFG, value | ((value ^ 15) << 4))


def pins(dut):
    return int(dut.ow_oe.value), int(dut.ow_o.value)


def crc_step(crc, bit):
    m = (crc & 1) ^ bit
    return (crc >> 1) ^ (0x8C if m else 0)


async def check_byte_slots(dut, kinds, samples, crc):
    """The first slot is already started. OD, divisor zero, APU disabled."""
    for index in range(8):
        kind = kinds[index]
        length = 30 if kind == 0 else 4
        if kind == 0:
            total = 40
        elif kind == 1:
            total = 34
        else:
            total = 36

        for t in range(1, total + 1):
            wire = 0 if kind == 2 and samples[index] == 0 and t <= 9 else 1
            status = await step(dut, STATUS, wire=wire)
            if t == total and index != 7:
                expected_pins = (1, 0)
            elif t < length:
                expected_pins = (1, 0)
            else:
                expected_pins = (0, 1)
            assert pins(dut) == expected_pins, (index, t, pins(dut), expected_pins)
            if t < total:
                assert status & 1
                assert ((status >> 20) & 7) == index
            else:
                assert ((status >> 20) & 7) == ((index + 1) & 7)
                assert bool(status & 1) == (index != 7)
            if t == 8:
                crc = crc_step(crc, samples[index])
    return crc


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    defaults = {
        CMD: 0, STATUS: 0x10, CFG: 0, IFLAG: 0, IEN: 0,
        DIVSTD: 3, DIVOD: 0, FILT: 0, TMO: 255, BLEN: 0,
        FCTRL: 0, TXDATA: 0, RXDATA: 0, RSR: 0, CRC: 0,
        ID: 0x4F574D31,
    }
    for addr in defaults:
        assert await peek(dut, addr) == defaults[addr], addr
        assert await peek(dut, 0xABCD0000 | addr | 3) == defaults[addr]
    assert pins(dut) == (0, 1)
    assert int(dut.spu_o.value) == 0
    assert int(dut.IRQ.value) == 0

    for addr, value, mask in [
        (IEN, 0xFFFFE5A5, 0x1FFF),
        (DIVSTD, 0xABCDE157, 0xFF),
        (DIVOD, 0xABCDEF92, 0xFF),
        (FILT, 0x1234567B, 0xF),
        (TMO, 0x12345671, 0xFF),
        (BLEN, 0x1234567D, 0x1F),
        (FCTRL, 0xFFFF00FF, 0x77),
    ]:
        await wr(dut, addr | 0x12000003, value)
        assert await peek(dut, addr) == (value & mask), addr

    for addr in (STATUS, RSR, ID, RXDATA):
        await wr(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, ID) == 0x4F574D31
    for addr in (0x40, 0x80, 0xFC):
        await wr(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0

    await wr(dut, IEN, 1 << 6)
    await wr(dut, IFLAG, 0x1FFF)
    await cfg(dut, 1)
    assert await peek(dut, CFG) == 1
    await wr(dut, CFG, 0x11)
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, IFLAG) & (1 << 6)
    assert int(dut.IRQ.value) == 1
    await wr(dut, IFLAG, 1 << 6)
    assert int(dut.IRQ.value) == 1
    assert await peek(dut, IFLAG) == 1 << 10  # AUDIT FIX: FCTRL still holds TXTH=7 > TXLVL=0, so TXLOW (bit 10) sets at every edge (was == 0)
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, CFG) == 1

    await wr(dut, CMD, 0xAB07)
    assert await peek(dut, IFLAG) & (1 << 5)
    assert await peek(dut, CMD) == 0
    await wr(dut, BLEN, 0)
    await wr(dut, IFLAG, 0x1FFF)
    await wr(dut, CMD, 0x1236)
    assert await peek(dut, IFLAG) & (1 << 5)
    assert await peek(dut, CMD) == 0
    await wr(dut, CMD, 0xABFA)
    assert await peek(dut, CMD) == 0xAB0A


@cocotb.test()
async def fifo_and_thresholds(dut):
    await start(dut)
    for i, value in enumerate((0x12, 0x34, 0x56, 0x78)):
        await wr(dut, TXDATA, value)
        status = await peek(dut, STATUS)
        assert ((status >> 12) & 7) == i + 1
    await wr(dut, TXDATA, 0x99)
    assert await peek(dut, IFLAG) & (1 << 7)
    assert ((await peek(dut, STATUS) >> 12) & 7) == 4

    await wr(dut, FCTRL, 0x45)
    assert await peek(dut, FCTRL) == 0x45
    assert await peek(dut, IFLAG) & (1 << 10)
    await wr(dut, IFLAG, 1 << 10)
    assert await peek(dut, IFLAG) & (1 << 10)

    await wr(dut, FCTRL, 0x100)
    assert ((await peek(dut, STATUS) >> 12) & 7) == 0
    assert await peek(dut, FCTRL) == 0
    await wr(dut, IFLAG, 0x1FFF)
    await step(dut, RXDATA, access=1)
    assert await peek(dut, IFLAG) & (1 << 9)
    assert await peek(dut, RXDATA) == 0


@cocotb.test()
async def input_filter(dut):
    await start(dut)
    for filt in (0, 1, 4, 15):
        await step(dut, wire=1)
        for unused in range(25):
            await step(dut, wire=1)
        await wr(dut, FILT, filt)
        s1 = 1
        s2 = 1
        f = 1
        run = 0
        sequence = (
            [0] * (filt + 5) + [1] * (filt + 5) +
            [0] * 2 + [1] * 3 + [0] * (filt + 8) +
            [1] * (filt + 8)
        )
        for wire in sequence:
            old_s1 = s1
            old_s2 = s2
            s1 = wire
            s2 = old_s1
            if old_s2 == f:
                run = 0
            elif run >= filt:
                f = old_s2
                run = 0
            else:
                run += 1
            status = await step(dut, STATUS, wire=wire)
            assert ((status >> 4) & 1) == f, (filt, wire, run, status)


@cocotb.test()
async def bit_timing_active_pullup_and_spu(dut):
    await start(dut)
    await wr(dut, DIVOD, 0)
    await cfg(dut, 3)
    for bit in (1, 0):
        await wr(dut, CMD, (bit << 8) | 2)
        assert pins(dut) == (1, 0)
        length = 4 if bit else 30
        total = 36 if bit else 40
        for t in range(1, total + 1):
            status = await step(dut)
            if t < length:
                expected = (1, 0)
            elif t == length + 4:
                expected = (1, 1)
            else:
                expected = (0, 1)
            assert pins(dut) == expected, (bit, t, pins(dut))
            assert bool(status & 1) == (t < total)
            if t >= 8:
                assert ((status >> 7) & 1) == bit
            assert ((status >> 20) & 7) == (1 if t == total else 0)
        assert await peek(dut, IFLAG) & 1

    await cfg(dut, 5)
    await wr(dut, CMD, 0x0102)
    for unused in range(36):
        await step(dut)
    assert int(dut.spu_o.value) == 1
    assert pins(dut) == (0, 1)
    assert (await peek(dut, STATUS)) & 8
    assert await peek(dut, CFG) == 5
    await cfg(dut, 5)
    assert int(dut.spu_o.value) == 1
    await wr(dut, CMD, 0x0102)
    assert int(dut.spu_o.value) == 0
    assert pins(dut) == (1, 0)
    assert await peek(dut, CFG) == 1
    await wr(dut, CMD, 0x0A)
    assert pins(dut) == (0, 1)
    assert await peek(dut, IFLAG) & (1 << 4)

    await cfg(dut, 8)
    assert pins(dut) == (1, 0)
    await cfg(dut, 0)
    assert pins(dut) == (0, 1)


@cocotb.test()
async def bytes_crc_and_rx_fifo(dut):
    await start(dut)
    await cfg(dut, 1)
    crc = 0
    sent = 0xA6
    await wr(dut, CMD, (sent << 8) | 3)
    kinds = [1 if (sent >> i) & 1 else 0 for i in range(8)]
    bits = [(sent >> i) & 1 for i in range(8)]
    crc = await check_byte_slots(dut, kinds, bits, crc)
    assert await peek(dut, RSR) == sent
    assert await peek(dut, CRC) == crc

    received = (0x53, 0xC9, 0x00, 0xFF, 0xA5)
    for byte in received:
        await wr(dut, CMD, 4)
        bits = [(byte >> i) & 1 for i in range(8)]
        crc = await check_byte_slots(dut, [2] * 8, bits, crc)
        assert await peek(dut, RSR) == byte
        assert await peek(dut, CRC) == crc

    status = await peek(dut, STATUS)
    assert ((status >> 16) & 7) == 4
    assert await peek(dut, IFLAG) & (1 << 8)
    for byte in received[:4]:
        assert await peek(dut, RXDATA) == byte
        await step(dut, RXDATA, access=1)
    assert await peek(dut, RXDATA) == 0
    assert ((await peek(dut, STATUS) >> 16) & 7) == 0
    await wr(dut, CRC, 0xFFFFFFFF)
    assert await peek(dut, CRC) == 0


@cocotb.test()
async def block_stall_and_transfer(dut):
    await start(dut)
    await cfg(dut, 1)
    await wr(dut, BLEN, 1)
    await wr(dut, CMD, 6)
    status = await peek(dut, STATUS)
    assert status & 1
    assert status & 4
    assert await peek(dut, IFLAG) & (1 << 12)
    assert pins(dut) == (0, 1)

    byte = 0x69
    await wr(dut, TXDATA, byte)
    status = await step(dut)
    assert status & 1
    assert not (status & 4)
    assert ((status >> 12) & 7) == 0
    assert pins(dut) == (1, 0)
    kinds = [2 if (byte >> i) & 1 else 0 for i in range(8)]
    bits = [(byte >> i) & 1 for i in range(8)]
    crc = await check_byte_slots(dut, kinds, bits, 0)
    assert await peek(dut, BLEN) == 0
    assert await peek(dut, CRC) == crc
    assert await peek(dut, RXDATA) == byte
    assert ((await peek(dut, STATUS) >> 16) & 7) == 1

    await wr(dut, FCTRL, 0x200)
    await wr(dut, BLEN, 1)
    await wr(dut, CMD, 0x0306)
    crc = await check_byte_slots(dut, [2] * 8, [1] * 8, crc)
    assert await peek(dut, CRC) == crc
    assert await peek(dut, BLEN) == 0
    assert ((await peek(dut, STATUS) >> 16) & 7) == 0


@cocotb.test()
async def recovery_timeout_and_abort(dut):
    await start(dut)
    await cfg(dut, 5)
    await wr(dut, TMO, 3)
    for unused in range(8):
        await step(dut, wire=0)
    await wr(dut, CMD, 0x0102, wire=0)
    assert pins(dut) == (0, 1)
    for t in range(1, 5):
        status = await step(dut, wire=0)
        if t < 4:
            assert (status & 3) == 3
        else:
            assert (status & 3) == 0
        assert pins(dut) == (0, 1)
    flags = await peek(dut, IFLAG, wire=0)
    assert flags & (1 << 3)
    assert not (flags & 1)
    assert int(dut.spu_o.value) == 0
    assert await peek(dut, CFG, wire=0) == 5

    await wr(dut, CMD, 0x55AA, wire=0)
    assert await peek(dut, CMD, wire=0) == 0x550A
    assert await peek(dut, CFG, wire=0) == 1
    for unused in range(8):
        await step(dut, wire=1)
    await wr(dut, IFLAG, 0x1FFF)
    await wr(dut, CMD, 0x0002)
    assert pins(dut) == (1, 0)
    await wr(dut, CFG, 0xF0)
    assert pins(dut) == (1, 0)
    assert await peek(dut, IFLAG) & (1 << 6)
    await wr(dut, CMD, 0x0103)
    assert await peek(dut, IFLAG) & (1 << 5)
    assert await peek(dut, CMD) == 2
    await wr(dut, CMD, 0x440A)
    assert pins(dut) == (0, 1)
    assert await peek(dut, IFLAG) & (1 << 4)
    assert not ((await peek(dut, STATUS)) & 1)


@cocotb.test()
async def overdrive_reset_presence_and_short(dut):
    await start(dut)
    await wr(dut, DIVOD, 1)
    await cfg(dut, 1)
    await wr(dut, CMD, 1)
    assert pins(dut) == (0, 1)
    for t in range(1, 969):
        wire = 0 if 600 <= t <= 655 else 1
        status = await step(dut, STATUS, wire=wire)
        if 20 <= t < 580:
            assert pins(dut) == (1, 0), t
        else:
            assert pins(dut) == (0, 1), t
        assert bool(status & 1) == (t < 968), t
        assert not (status & (1 << 6))
        assert bool(status & (1 << 5)) == (t >= 648), t
        assert ((status >> 20) & 7) == 0
    flags = await peek(dut, IFLAG)
    assert flags & 1
    assert flags & 2
    assert not (flags & 4)

    await wr(dut, IFLAG, 0x1FFF)
    for unused in range(8):
        await step(dut, wire=0)
    await wr(dut, CMD, 1, wire=0)
    for t in range(1, 587):
        status = await step(dut, wire=0)
        assert bool(status & 1) == (t < 586)
    assert status & (1 << 6)
    assert not (status & (1 << 5))
    flags = await peek(dut, IFLAG, wire=0)
    assert flags & 1
    assert flags & 4
    assert not (flags & 2)
