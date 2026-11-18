import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLK_NS = 10

CMD = 0x00
CFG = 0x04
DIV = 0x08
LINE = 0x0C
STATUS = 0x10
INTF = 0x14
INTE = 0x18
TXDATA = 0x1C
RXDATA = 0x20
BCNT = 0x24
CRC = 0x28
RDATA = 0x2C
CTRL = 0x30


async def start(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)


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
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def step(dut):
    """Sample after the next rising edge; return at the following falling edge."""
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    result = (
        int(dut.PRDATA.value),
        int(dut.ow_oe.value),
        int(dut.ow_o.value),
        int(dut.spu_o.value),
        int(dut.IRQ.value),
        int(dut.PREADY.value),
    )
    await FallingEdge(dut.PCLK)
    return result


async def configure(dut, value):
    await write(dut, CFG, value | (((~value) & 15) << 4))


async def clear_flags(dut):
    await write(dut, INTF, 0xFFF)


async def wait_idle(dut, limit=2000):
    for _ in range(limit):
        status = await read(dut, STATUS)
        if not (status & 1):
            return status
    assert False, "command did not finish"


async def wait_status(dut, mask, limit=2000):
    for _ in range(limit):
        status = await read(dut, STATUS)
        if status & mask:
            return status
    assert False, "status condition did not occur"


def crc_bit(crc, bit):
    feedback = (crc & 1) ^ bit
    return (crc >> 1) ^ (0x8C if feedback else 0)


def crc_byte(crc, byte):
    for bit in range(8):
        crc = crc_bit(crc, (byte >> bit) & 1)
    return crc


@cocotb.test()
async def registers_and_apb(dut):
    await start(dut)
    assert await read(dut, CMD) == 0
    assert await read(dut, CFG) == 0
    assert await read(dut, DIV) == 0x1863
    assert await read(dut, LINE) == 0x4003
    assert await read(dut, STATUS) == 0x40
    assert await read(dut, INTF) == 0x800
    assert await read(dut, INTE) == 0
    assert await read(dut, RXDATA) == 0
    assert await read(dut, BCNT) == 0
    assert await read(dut, CRC) == 0
    assert await read(dut, RDATA) == 0
    assert await read(dut, TXDATA) == 0
    assert await read(dut, CTRL) == 0

    await write(dut, DIV, 0xABCD1234)
    assert await read(dut, DIV) == 0x1234
    await write(dut, LINE, 0xFFFFA5F9)
    assert await read(dut, LINE) == 0xA509
    await write(dut, BCNT, 0x123456AB)
    await write(dut, CRC, 0x123456CD)
    await write(dut, INTE, 0xFFFFA5A5)
    assert await read(dut, BCNT) == 0xAB
    assert await read(dut, CRC) == 0xCD
    assert await read(dut, INTE) == 0x5A5

    for value in range(16):
        await configure(dut, value)
        assert await read(dut, CFG) == value
    await clear_flags(dut)
    await write(dut, CFG, 0x00)
    assert await read(dut, CFG) == 15
    assert (await read(dut, INTF)) & 0x80

    await write(dut, 0x10008, 0x55AA)
    assert await read(dut, 0xFFFF000B) == 0x55AA
    await write(dut, 0x48, 0x1111)
    assert await read(dut, DIV) == 0x55AA
    for addr in (0x34, 0x38, 0x3C, 0x40, 0x104, 0x10040):
        assert await read(dut, addr) == 0

    await write(dut, STATUS, 0xFFFFFFFF)
    await write(dut, RDATA, 0xFFFFFFFF)
    await write(dut, RXDATA, 0xFFFFFFFF)
    assert await read(dut, RDATA) == 0

    await write(dut, BCNT, 0)
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15, 6):
        await clear_flags(dut)
        await write(dut, CMD, 0xA0F0 | op)
        assert await read(dut, CMD) == 0
        assert (await read(dut, INTF)) & 0x80
        assert not ((await read(dut, STATUS)) & 1)


@cocotb.test()
async def filter_delay_and_glitches(dut):
    await start(dut)
    for filt in (0, 1, 3, 7, 15):
        await write(dut, LINE, (64 << 8) | filt)
        dut.PADDR.value = STATUS
        for _ in range(20):
            await step(dut)

        dut.ow_i.value = 0
        for edge in range(1, filt + 4):
            status = (await step(dut))[0]
            expected = 0 if edge == filt + 3 else 1
            assert ((status >> 6) & 1) == expected

        dut.ow_i.value = 1
        for edge in range(1, filt + 4):
            status = (await step(dut))[0]
            expected = 1 if edge == filt + 3 else 0
            assert ((status >> 6) & 1) == expected

        if filt:
            dut.ow_i.value = 0
            for _ in range(filt):
                assert ((await step(dut))[0] & 0x40) != 0
            dut.ow_i.value = 1
            for _ in range(filt + 6):
                assert ((await step(dut))[0] & 0x40) != 0


@cocotb.test()
async def bit_slot_timing_and_pullups(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)

    for od, bit, apu, spu in (
        (0, 1, 0, 0), (0, 0, 1, 0),
        (1, 1, 1, 0), (1, 0, 0, 0),
        (0, 1, 1, 1), (1, 0, 1, 1),
    ):
        value = od | (spu << 1) | (apu << 2)
        await configure(dut, value)
        await clear_flags(dut)
        await write(dut, CMD, (bit << 8) | 2)
        dut.PADDR.value = STATUS
        release = (4 if od else 6) if bit else (30 if od else 60)
        sample = 8 if od else 15
        end = (36 if bit else 40) if od else 70
        for tick in range(end + 1):
            status, oe, out, strong, _, ready = await step(dut)
            assert ready == 1
            assert (status & 1) == (0 if tick == end else 1)
            if tick < release:
                expected = (1, 0, 0)
            elif spu:
                expected = (1, 1, 1)
            elif apu and tick < release + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert (oe, out, strong) == expected, (od, bit, tick)
            assert ((status >> 7) & 1) == strong
            if tick >= sample:
                assert ((status >> 3) & 1) == bit

        await step(dut)
        assert (await read(dut, INTF)) & 1
        if spu:
            assert (await read(dut, CFG)) & 2
            await write(dut, CTRL, 1)
            assert not int(dut.spu_o.value)
            assert not ((await read(dut, CFG)) & 2)


@cocotb.test()
async def byte_commands_and_crc(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0x5A)
    expected_crc = 0x5A

    for byte in (0x00, 0xFF, 0xA5, 0x96):
        await write(dut, CMD, (byte << 8) | 3)
        assert await read(dut, CMD) == (byte << 8) | 3
        await wait_idle(dut)
        expected_crc = crc_byte(expected_crc, byte)
        assert await read(dut, CRC) == expected_crc
        assert await read(dut, RDATA) == byte

    for byte in (0x00, 0xFF, 0xA5, 0x3C):
        await write(dut, CMD, 4)
        dut.PADDR.value = STATUS
        for tick in range(561):
            if tick < 560:
                slot_tick = tick % 70
                slot = tick // 70
                if slot_tick == 8 and not ((byte >> slot) & 1):
                    dut.ow_i.value = 0
                if slot_tick == 20:
                    dut.ow_i.value = 1
            status, oe, out, strong, _, _ = await step(dut)
            assert (status & 1) == (0 if tick == 560 else 1)
            if tick < 560:
                slot_tick = tick % 70
                assert (oe, out, strong) == (
                    (1, 0, 0) if slot_tick < 6 else (0, 0, 0)
                )
        dut.ow_i.value = 1
        expected_crc = crc_byte(expected_crc, byte)
        assert await read(dut, RDATA) == byte
        assert await read(dut, CRC) == expected_crc



async def _mon(dut):
    from cocotb.triggers import RisingEdge as _RE, ReadOnly as _RO
    n = 0; pb = 0; pc = None
    while True:
        await _RE(dut.PCLK); await _RO(); n += 1
        b = int(dut.busy.value); c = int(dut.crc.value)
        if b != pb or c != pc:
            dut._log.info("MON edge %d busy=%d crc=%#04x oe=%d o=%d", n, b, c, int(dut.ow_oe.value), int(dut.ow_o.value))
        pb, pc = b, c


@cocotb.test()
async def timeout_abort_and_interrupt(dut):
    await start(dut)
    cocotb.start_soon(_mon(dut))
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x0300)
    await write(dut, INTE, 0x80)
    await clear_flags(dut)
    await write(dut, CMD, 0)
    assert int(dut.IRQ.value) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, INTF, 0x80)
    assert int(dut.IRQ.value) == 1
    await step(dut)
    assert int(dut.IRQ.value) == 0

    dut.ow_i.value = 0
    dut.PADDR.value = STATUS
    for _ in range(6):
        await step(dut)
    await clear_flags(dut)
    await write(dut, CMD, 0x102)
    dut.PADDR.value = STATUS
    for check in range(4):
        status, oe, out, strong, _, _ = await step(dut)
        assert (oe, out, strong) == (0, 0, 0)
        assert bool(status & 1) == (check < 3)
        assert bool(status & 0x10000) == (check < 3)
    await step(dut)
    flags = await read(dut, INTF)
    assert (flags & 0x9) == 0x9

    dut.ow_i.value = 1
    for _ in range(8):
        await step(dut)
    await clear_flags(dut)
    await write(dut, TXDATA, 0x12)
    await write(dut, BCNT, 7)
    await write(dut, CRC, 0x93)
    await configure(dut, 6)
    await write(dut, CMD, 3)
    await write(dut, BCNT, 0x55)
    await write(dut, CFG, 0xF0)
    await write(dut, CMD, 4)
    assert await read(dut, BCNT) == 7
    assert await read(dut, CMD) == 3
    await write(dut, CTRL, 1)
    status = await read(dut, STATUS)
    assert not (status & 1)
    assert ((status >> 8) & 7) == 0
    assert await read(dut, CRC) == 0x93
    assert await read(dut, CFG) == 4
    flags = await read(dut, INTF)
    assert (flags & 0xC0) == 0xC0
    assert not (flags & 1)
    assert (int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.spu_o.value)) == (0, 0, 0)


@cocotb.test()
async def reset_presence_and_short(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await configure(dut, 4)
    await clear_flags(dut)
    await write(dut, CMD, 1)
    dut.PADDR.value = STATUS
    for tick in range(961):
        if tick == 500:
            dut.ow_i.value = 0
        if tick == 560:
            dut.ow_i.value = 1
        status, oe, out, strong, _, _ = await step(dut)
        assert (status & 1) == (0 if tick == 960 else 1)
        if tick < 480:
            expected = (1, 0, 0)
        elif tick < 482:
            expected = (1, 1, 0)
        else:
            expected = (0, 0, 0)
        assert (oe, out, strong) == expected
        if tick >= 550:
            assert status & 2
            assert not (status & 4)
    flags = await read(dut, INTF)
    assert (flags & 3) == 3

    await clear_flags(dut)
    await write(dut, CMD, 1)
    dut.PADDR.value = STATUS
    for tick in range(489):
        if tick == 470:
            dut.ow_i.value = 0
        status, _, _, _, _, _ = await step(dut)
        assert (status & 1) == (0 if tick == 488 else 1)
        if tick == 488:
            assert (status & 6) == 4
    dut.ow_i.value = 1
    await step(dut)
    flags = await read(dut, INTF)
    assert (flags & 5) == 5
    assert not (flags & 2)


@cocotb.test()
async def fifo_block_and_stalls(dut):
    await start(dut)
    await write(dut, DIV, 0)
    await write(dut, LINE, 0x4000)
    await write(dut, CRC, 0)
    data = (0x12, 0xA5, 0x00, 0xFF)
    for byte in data:
        await write(dut, TXDATA, byte)
    assert ((await read(dut, STATUS) >> 8) & 7) == 4
    await clear_flags(dut)
    await write(dut, TXDATA, 0x77)
    assert (await read(dut, INTF)) & 0x100

    await write(dut, BCNT, 4)
    await write(dut, CMD, 6)
    status = await wait_idle(dut)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    assert await read(dut, BCNT) == 0
    expected_crc = 0
    for byte in data:
        expected_crc = crc_byte(expected_crc, byte)
    assert await read(dut, CRC) == expected_crc
    assert await read(dut, RDATA) == data[-1]

    # A full RX FIFO causes a non-stalling block to discard its byte.
    await clear_flags(dut)
    await write(dut, TXDATA, 0x5A)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    assert await read(dut, BCNT) == 1
    flags = await read(dut, INTF)
    assert (flags & 0x21) == 0x21

    for byte in data:
        assert await read(dut, RXDATA) == byte
    await clear_flags(dut)
    assert await read(dut, RXDATA) == 0
    assert (await read(dut, INTF)) & 0x200

    # Empty TX ends immediately when STALL is disabled.
    await clear_flags(dut)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    assert ((await read(dut, INTF)) & 0x11) == 0x11
    assert await read(dut, BCNT) == 1

    # With STALL enabled, a later APB push releases the take wait.
    await configure(dut, 8)
    await clear_flags(dut)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    status = await wait_status(dut, 0x20000)
    assert status & 1
    assert not (status & 0x10000)
    await write(dut, TXDATA, 0x69)
    await wait_idle(dut)
    assert await read(dut, BCNT) == 0
    assert await read(dut, RXDATA) == 0x69

    # Fill RX again, then wait for space at the store of another byte.
    for byte in data:
        await write(dut, TXDATA, byte)
    await write(dut, BCNT, 4)
    await write(dut, CMD, 6)
    await wait_idle(dut)
    await write(dut, TXDATA, 0xC3)
    await write(dut, BCNT, 1)
    await write(dut, CMD, 6)
    status = await wait_status(dut, 0x20000)
    assert ((status >> 12) & 7) == 4
    assert await read(dut, BCNT) == 1
    assert await read(dut, RXDATA) == data[0]
    await wait_idle(dut)
    assert await read(dut, BCNT) == 0
    for byte in (data[1], data[2], data[3], 0xC3):
        assert await read(dut, RXDATA) == byte
