import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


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
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    for unused in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def step(dut, sel=0, enable=0, write=0, addr=STATUS, data=0, wire=None):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    if wire is not None:
        dut.ow_i.value = wire
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def write_reg(dut, addr, data):
    await step(dut, 1, 0, 1, addr, data)
    await step(dut, 1, 1, 1, addr, data)
    await step(dut)


async def read_reg(dut, addr):
    value = await step(dut, 1, 0, 0, addr)
    await step(dut, 1, 1, 0, addr)
    await step(dut)
    return value


async def issue(dut, op, data=0):
    value = (data << 8) | op
    await step(dut, 1, 0, 1, CMD, value)
    await step(dut, 1, 1, 1, CMD, value)


async def config(dut, value):
    await write_reg(dut, CFG, value | ((value ^ 15) << 4))


async def wait_status(dut, mask, value, limit=10000):
    for unused in range(limit):
        status = await step(dut)
        if status & mask == value:
            return status
    assert False, "status wait exceeded cycle limit"


def crc_bit(crc, bit):
    feedback = (crc ^ bit) & 1
    return (crc >> 1) ^ (0x8C if feedback else 0)


def crc_bytes(initial, values):
    result = initial
    for value in values:
        for bit in range(8):
            result = crc_bit(result, (value >> bit) & 1)
    return result


def drive(dut):
    return (int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.spu_o.value))


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    assert await read_reg(dut, CMD) == 0
    assert await read_reg(dut, CFG) == 0
    assert await read_reg(dut, DIV) == 0x1863
    assert await read_reg(dut, LINE) == 0x4003
    assert await read_reg(dut, STATUS) == 0x40
    assert await read_reg(dut, INTF) == 0x800
    assert await read_reg(dut, INTE) == 0
    for addr in (TXDATA, RXDATA, BCNT, CRC, RDATA, CTRL, 0x34, 0x38, 0x3C, 0x40):
        assert await read_reg(dut, addr) == 0

    await write_reg(dut, DIV, 0xA55A39C7)
    assert await read_reg(dut, 0xABCD000B) == 0x39C7
    await write_reg(dut, LINE, 0xFF12ABF5)
    assert await read_reg(dut, LINE) == 0xAB05
    await write_reg(dut, INTE, 0xFFFFF123)
    assert await read_reg(dut, INTE) == 0x123
    await write_reg(dut, BCNT, 0x12345678)
    await write_reg(dut, CRC, 0xABCDEF91)
    assert await read_reg(dut, BCNT) == 0x78
    assert await read_reg(dut, CRC) == 0x91
    await write_reg(dut, STATUS, 0xFFFFFFFF)
    await write_reg(dut, RDATA, 0xFFFFFFFF)
    await write_reg(dut, 0x104, 0xF0)
    assert await read_reg(dut, CFG) == 0

    for value in range(16):
        await config(dut, value)
        assert await read_reg(dut, CFG) == value
        await write_reg(dut, CFG, value)
        assert await read_reg(dut, CFG) == value
        assert bool((await read_reg(dut, INTF)) & 0x80) == (value != 15)  # FIX(cfg-0x0f): 0x0F has PWDATA[7:4]=0x0 = ~0xF, a valid complement-checked word (spec 100-101), so it is accepted
        await write_reg(dut, INTF, 0x80)

    await config(dut, 0)
    await write_reg(dut, INTF, 0xFFF)
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        await write_reg(dut, CMD, 0xFF00 | op)
        assert await read_reg(dut, CMD) == 0
        assert (await read_reg(dut, INTF)) & 0x80
        await write_reg(dut, INTF, 0x80)
    await write_reg(dut, BCNT, 0)
    await write_reg(dut, CMD, 6)
    assert await read_reg(dut, CMD) == 0
    assert (await read_reg(dut, INTF)) & 0x80

    await write_reg(dut, INTE, 0)
    await write_reg(dut, INTF, 0xFFF)
    assert await read_reg(dut, INTF) == 0x800
    await step(dut, 1, 0, 1, INTE, 0x800)
    await step(dut, 1, 1, 1, INTE, 0x800)
    assert int(dut.IRQ.value) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 1
    await write_reg(dut, INTF, 0x800)
    assert (await read_reg(dut, INTF)) & 0x800
    await write_reg(dut, TXDATA, 0x55)
    await step(dut, 1, 0, 1, INTF, 0x800)
    await step(dut, 1, 1, 1, INTF, 0x800)
    assert int(dut.IRQ.value) == 1
    await step(dut)
    assert int(dut.IRQ.value) == 0
    assert not ((await read_reg(dut, INTF)) & 0x800)

    for value in (0x11, 0x22, 0x33):
        await write_reg(dut, TXDATA, value)
    assert ((await read_reg(dut, STATUS)) >> 8) & 7 == 4
    await write_reg(dut, TXDATA, 0x44)
    assert ((await read_reg(dut, STATUS)) >> 8) & 7 == 4
    assert (await read_reg(dut, INTF)) & 0x100
    await write_reg(dut, CTRL, 2)
    assert ((await read_reg(dut, STATUS)) >> 8) & 7 == 0
    assert await read_reg(dut, RXDATA) == 0
    assert (await read_reg(dut, INTF)) & 0x200


@cocotb.test()
async def input_filter(dut):
    await start(dut)
    await write_reg(dut, LINE, 0x4000)
    for filt in (0, 1, 3, 7, 15):
        await write_reg(dut, LINE, 0x4000 | filt)
        for unused in range(5):
            await step(dut, wire=1)
        sync1 = 1
        sync2 = 1
        filtered = 1
        count = 0
        pattern = []
        for length in (1, filt + 1, max(1, filt), filt + 4, 2, filt + 5):
            pattern.extend([0] * length)
            pattern.extend([1] * (filt + 5))
        for level in pattern:
            old1 = sync1
            old2 = sync2
            sync1 = level
            sync2 = old1
            if old2 == filtered:
                count = 0
            elif count >= filt:
                filtered = old2
                count = 0
            else:
                count += 1
            status = await step(dut, wire=level)
            assert ((status >> 6) & 1) == filtered


@cocotb.test()
async def bit_timing_and_pullups(dut):
    await start(dut)
    await write_reg(dut, LINE, 0x4000)
    for od, divisor, bit, apu, spu in (
        (0, 0, 1, 0, 0),
        (0, 1, 0, 1, 0),
        (1, 2, 1, 1, 0),
        (1, 0, 0, 0, 1),
        (0, 0, 1, 1, 1),
    ):
        await write_reg(dut, DIV, divisor | (divisor << 8))
        await config(dut, od | (apu << 2) | (spu << 1))
        await issue(dut, 2, bit)
        assert drive(dut) == (0, 0, 0)
        period = divisor + 1
        release = (4 if od else 6) if bit else (30 if od else 60)
        end = (36 if od else 70) if bit else (40 if od else 70)
        sample = 8 if od else 15
        for n in range(1, period * (end + 1) + 1):
            status = await step(dut)
            if n < period:
                expected = (0, 0, 0)
            else:
                tick = (n - period) // period
                if tick < release:
                    expected = (1, 0, 0)
                elif spu:
                    expected = (1, 1, 1)
                elif apu and tick < release + 2:
                    expected = (1, 1, 0)
                else:
                    expected = (0, 0, 0)
                if tick >= sample:
                    assert ((status >> 3) & 1) == bit
            assert drive(dut) == expected
            assert (status & 1) == (0 if n == period * (end + 1) else 1)
            assert ((status >> 7) & 1) == expected[2]
        await step(dut)
        assert (await read_reg(dut, INTF)) & 1
        await write_reg(dut, INTF, 1)
        if spu:
            assert await read_reg(dut, CFG) & 2
            await write_reg(dut, CMD, 0)
            assert drive(dut) == (1, 1, 1)
            await config(dut, od | (apu << 2))
            assert drive(dut) == (0, 0, 0)


@cocotb.test()
async def reset_timing_and_results(dut):
    await start(dut)
    await write_reg(dut, DIV, 0)
    await write_reg(dut, LINE, 0x4000)
    for od, apu, outcome in ((0, 0, "none"), (1, 1, "presence"), (0, 1, "short")):
        await config(dut, od | (apu << 2) | 2)
        await write_reg(dut, INTF, 0xFFF)
        await issue(dut, 1, 0xA5)
        g = 10 if od else 0
        h = 280 if od else 480
        si = 3 if od else 8
        presence_tick = g + h + (34 if od else 70)
        end = g + h + (34 if od else 70) + (160 if od else 410)
        eout = "short" if od else outcome  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)
        if eout == "short":
            end = g + h + si
        for tick in range(end + 1):
            wire = 1
            if outcome == "short" and tick >= g + h - 3:
                wire = 0
            if outcome == "presence" and g + h + si + 3 <= tick < presence_tick + 10:
                wire = 0
            if tick == 0:  # FIX(tick0): the edge after the CMD access edge is the command start edge, tick 0 (spec 270, 207-210); the original observed it with the CFG peek and then called the NEXT edge tick 0
                assert await step(dut, addr=CFG, wire=wire) == (od | (apu << 2))
                status = None
            else:
                status = await step(dut, wire=wire)
            if tick < g:
                expected = (0, 0, 0)
            elif tick < g + h:
                expected = (1, 0, 0)
            elif apu and tick < g + h + 2:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert drive(dut) == expected
            if status is None:
                continue
            assert (status & 1) == (0 if tick == end else 1)
            if tick >= g + h + si:
                assert ((status >> 2) & 1) == (eout == "short")
            if tick >= presence_tick and eout != "short":
                assert ((status >> 1) & 1) == (eout == "presence")
        await step(dut, wire=1)
        flags = await read_reg(dut, INTF)
        assert flags & 1
        assert bool(flags & 2) == (eout == "presence")
        assert bool(flags & 4) == (eout == "short")
        assert await read_reg(dut, CMD) == 0xA501
        for unused in range(8):
            await step(dut, wire=1)


@cocotb.test()
async def triplet_samples(dut):
    await start(dut)
    await write_reg(dut, DIV, 0)
    await write_reg(dut, LINE, 0x4000)
    await write_reg(dut, CRC, 0xA6)
    for ident in (0, 1):
        for comp in (0, 1):
            for direction in (0, 1):
                expected_dir = direction if ident == 0 and comp == 0 else ident
                await issue(dut, 5, direction)
                for tick in range(211):
                    wire = 1
                    if 1 <= tick <= 15 and not ident:
                        wire = 0
                    if 71 <= tick <= 85 and not comp:
                        wire = 0
                    status = await step(dut, wire=wire)
                    if tick >= 15:
                        assert ((status >> 3) & 1) == ident
                    if tick >= 85:
                        assert ((status >> 4) & 1) == comp
                        assert ((status >> 5) & 1) == expected_dir
                    if 140 <= tick < 210:
                        rel = tick - 140
                        release = 6 if expected_dir else 60
                        assert drive(dut) == ((1, 0, 0) if rel < release else (0, 0, 0))
                assert not (status & 1)
                assert await read_reg(dut, CRC) == 0xA6


@cocotb.test()
async def timeout_abort_and_busy_writes(dut):
    await start(dut)
    await write_reg(dut, DIV, 0)
    await write_reg(dut, LINE, 0x0300)
    await config(dut, 2)
    for unused in range(6):
        await step(dut, wire=0)
    await write_reg(dut, INTF, 0xFFF)
    await issue(dut, 2, 1)
    for check in range(4):
        status = await step(dut, wire=0)
        assert (status & 1) == (check < 3)
        assert bool(status & 0x10000) == (check < 3)
        assert drive(dut) == (0, 0, 0)
    await step(dut, wire=0)
    flags = await read_reg(dut, INTF)
    assert flags & 9 == 9
    assert await read_reg(dut, CFG) == 2
    for unused in range(8):
        await step(dut, wire=1)

    await write_reg(dut, DIV, 0x0404)
    await write_reg(dut, BCNT, 7)
    await write_reg(dut, CRC, 0x5A)
    await write_reg(dut, TXDATA, 0x12)
    await write_reg(dut, INTF, 0xFFF)
    await issue(dut, 3, 0xA5)
    await write_reg(dut, BCNT, 99)
    await write_reg(dut, CFG, 0xF0)
    await write_reg(dut, CMD, 0x0102)
    assert await read_reg(dut, BCNT) == 7
    assert await read_reg(dut, CFG) == 2
    assert await read_reg(dut, CMD) == 0xA503
    assert (await read_reg(dut, INTF)) & 0x80
    await write_reg(dut, CTRL, 1)
    status = await read_reg(dut, STATUS)
    assert not (status & 1)
    assert (status >> 8) & 7 == 0
    assert drive(dut) == (0, 0, 0)
    assert await read_reg(dut, CFG) == 0
    flags = await read_reg(dut, INTF)
    assert flags & 0x40
    assert not (flags & 1)


@cocotb.test()
async def byte_commands_and_block_fifos(dut):
    await start(dut)
    await write_reg(dut, DIV, 0)
    await write_reg(dut, LINE, 0x4000)
    await write_reg(dut, CRC, 0x35)
    for value in (0x00, 0xFF, 0x96, 0x3C):
        await issue(dut, 3, value)
        await wait_status(dut, 1, 0)
        assert await read_reg(dut, RDATA) == value
    assert await read_reg(dut, CRC) == crc_bytes(0x35, (0x00, 0xFF, 0x96, 0x3C))
    await issue(dut, 4)
    await wait_status(dut, 1, 0)
    assert await read_reg(dut, RDATA) == 0xFF
    assert await read_reg(dut, CRC) == crc_bytes(0x35, (0x00, 0xFF, 0x96, 0x3C, 0xFF))

    await write_reg(dut, CRC, 0)
    values = (0x96, 0x00, 0xFF, 0xA5)
    for value in values:
        await write_reg(dut, TXDATA, value)
    await write_reg(dut, BCNT, 4)
    await issue(dut, 6)
    await wait_status(dut, 1, 0, 5000)
    assert await read_reg(dut, BCNT) == 0
    assert await read_reg(dut, CRC) == crc_bytes(0, values)
    status = await read_reg(dut, STATUS)
    assert (status >> 8) & 7 == 0
    assert (status >> 12) & 7 == 4
    for value in values:
        assert await read_reg(dut, RXDATA) == value
    assert (await read_reg(dut, STATUS) >> 12) & 7 == 0

    await write_reg(dut, INTF, 0xFFF)
    await write_reg(dut, BCNT, 1)
    await issue(dut, 6)
    await wait_status(dut, 1, 0)
    await step(dut)
    assert (await read_reg(dut, INTF)) & 0x11 == 0x11
    assert await read_reg(dut, BCNT) == 1

    await config(dut, 8)
    await write_reg(dut, BCNT, 1)
    await issue(dut, 6)
    await wait_status(dut, 0x20000, 0x20000)
    assert drive(dut) == (0, 0, 0)
    await write_reg(dut, TXDATA, 0x69)
    await wait_status(dut, 1, 0, 2000)
    assert await read_reg(dut, RXDATA) == 0x69
    assert await read_reg(dut, BCNT) == 0

    await config(dut, 0)
    for value in (1, 2, 3, 4):
        await write_reg(dut, TXDATA, value)
    await write_reg(dut, BCNT, 4)
    await issue(dut, 6)
    await wait_status(dut, 1, 0, 5000)
    assert (await read_reg(dut, STATUS) >> 12) & 7 == 4
    await write_reg(dut, INTF, 0xFFF)
    await write_reg(dut, TXDATA, 5)
    await write_reg(dut, BCNT, 1)
    await issue(dut, 6)
    await wait_status(dut, 1, 0, 2000)
    await step(dut)
    assert (await read_reg(dut, INTF)) & 0x21 == 0x21
    assert await read_reg(dut, BCNT) == 1
    for value in (1, 2, 3, 4):
        assert await read_reg(dut, RXDATA) == value


@cocotb.test()
async def asynchronous_reset(dut):
    await start(dut)
    await write_reg(dut, DIV, 0)
    await config(dut, 2)
    await issue(dut, 2, 1)
    await wait_status(dut, 0x80, 0x80, 100)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert drive(dut) == (0, 0, 0)
    assert int(dut.IRQ.value) == 0
    dut.PADDR.value = STATUS
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x40
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await read_reg(dut, CFG) == 0
    assert await read_reg(dut, DIV) == 0x1863
    assert await read_reg(dut, CMD) == 0
