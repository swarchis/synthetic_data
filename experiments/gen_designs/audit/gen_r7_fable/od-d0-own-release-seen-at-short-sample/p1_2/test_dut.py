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
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    for _ in range(3):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def step(dut, addr=STATUS, sel=0, enable=0, write=0, data=0, wire=1):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PWDATA.value = data
    dut.ow_i.value = wire
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    return (
        int(dut.PRDATA.value),
        int(dut.ow_oe.value),
        int(dut.ow_o.value),
        int(dut.spu_o.value),
        int(dut.IRQ.value),
    )


async def wr(dut, addr, data, wire=1):
    return await step(dut, addr, 1, 1, 1, data, wire)


async def peek(dut, addr, wire=1):
    return (await step(dut, addr, wire=wire))[0]


async def rd(dut, addr, wire=1):
    value = await peek(dut, addr, wire)
    await step(dut, addr, 1, 1, 0, 0, wire)
    return value


def cfg_value(bits):
    return bits | (((~bits) & 15) << 4)


def crc_step(crc, bit):
    return (crc >> 1) ^ (0x8C if ((crc ^ bit) & 1) else 0)


async def clear_flags(dut):
    await wr(dut, IFLAG, 0x1FFF)


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    defaults = {
        CMD: 0, STATUS: 0x10, CFG: 0, IFLAG: 0, IEN: 0,
        DIVSTD: 3, DIVOD: 0, FILT: 0, TMO: 255, BLEN: 0,
        FCTRL: 0, TXDATA: 0, RXDATA: 0, RSR: 0, CRC: 0,
        ID: 0x4F574D31,
    }
    for addr, expected in defaults.items():
        assert await peek(dut, addr) == expected

    for addr, mask in [
        (IEN, 0x1FFF), (DIVSTD, 0xFF), (DIVOD, 0xFF),
        (FILT, 0xF), (TMO, 0xFF), (BLEN, 0x1F),
    ]:
        await wr(dut, addr, 0xFFFFA5C3)
        assert await peek(dut, addr) == (0xA5C3 & mask)
        await wr(dut, addr, 0)
        assert await peek(dut, addr) == 0

    await wr(dut, FCTRL, 0xFFFFFFFA)
    assert await peek(dut, FCTRL) == 0x72
    await wr(dut, FCTRL, 0)
    await clear_flags(dut)

    for bits in range(8):
        await wr(dut, CFG, 0xABCD0000 | cfg_value(bits))
        assert await peek(dut, CFG) == bits
    await wr(dut, CFG, cfg_value(0))
    await wr(dut, CFG, 0x00)
    assert await peek(dut, CFG) == 0
    assert (await peek(dut, IFLAG)) & (1 << 6)

    await clear_flags(dut)
    for addr in (STATUS, RXDATA, RSR, ID, 0x40, 0xFC):
        await wr(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, ID) == 0x4F574D31
    assert await peek(dut, RSR) == 0
    assert await peek(dut, 0x40) == 0
    assert await peek(dut, 0xFFFF01FD) == 0

    await wr(dut, DIVSTD, 0x69)
    for addr in (0x14, 0x15, 0x16, 0x17, 0x12340114):
        assert await peek(dut, addr) == 0x69
    await step(dut, DIVSTD, 0, 1, 1, 0x12)
    await step(dut, DIVSTD, 1, 0, 1, 0x34)
    assert await peek(dut, DIVSTD) == 0x69

    await clear_flags(dut)
    await wr(dut, IEN, 1 << 6)
    result = await wr(dut, CFG, 0)
    assert result[4] == 0
    result = await step(dut, IFLAG)
    assert result[0] & (1 << 6)
    assert result[4] == 1
    result = await wr(dut, IFLAG, 1 << 6)
    assert result[4] == 1
    result = await step(dut, IFLAG)
    assert result[0] == 0
    assert result[4] == 0

    await wr(dut, CMD, 0x5A00)
    assert await peek(dut, CMD) == 0
    assert (await peek(dut, IFLAG)) & (1 << 5)
    await clear_flags(dut)
    await wr(dut, CMD, 0xCAFA)
    assert await peek(dut, CMD) == 0xCA0A
    assert await peek(dut, IFLAG) == 0


@cocotb.test()
async def filter_and_fifo_control(dut):
    await start(dut)
    for length in (0, 1, 3, 15):
        await wr(dut, FILT, length)
        for _ in range(20):
            await step(dut, wire=1)
        for level in (0, 1):
            for n in range(length + 3):
                status = await peek(dut, STATUS, level)
                expected = level if n == length + 2 else 1 - level
                assert ((status >> 4) & 1) == expected

    await wr(dut, FILT, 0)
    for _ in range(5):
        await step(dut, wire=1)
    await clear_flags(dut)

    for i in range(4):
        await wr(dut, TXDATA, 0x100 + i)
        assert ((await peek(dut, STATUS)) >> 12) & 7 == i + 1
    await wr(dut, TXDATA, 0xEE)
    assert ((await peek(dut, STATUS)) >> 12) & 7 == 4
    assert (await peek(dut, IFLAG)) & (1 << 7)

    await clear_flags(dut)
    await wr(dut, FCTRL, 5)
    await step(dut)
    assert (await peek(dut, IFLAG)) & (1 << 10)
    await wr(dut, IFLAG, 1 << 10)
    assert (await peek(dut, IFLAG)) & (1 << 10)
    await wr(dut, FCTRL, 0x100)
    assert ((await peek(dut, STATUS)) >> 12) & 7 == 0
    assert await peek(dut, FCTRL) == 0

    await clear_flags(dut)
    assert await rd(dut, RXDATA) == 0
    assert (await peek(dut, IFLAG)) & (1 << 9)


async def run_slots(dut, opcode, arg, kinds, samples, state):
    """Run a divisor-zero overdrive command, checking every slot edge."""
    result = await wr(dut, CMD, (arg << 8) | opcode)
    assert result[0] == ((arg << 8) | opcode)
    assert (result[1], result[2]) == (1, 0)
    assert result[3] == 0

    for index, kind in enumerate(kinds):
        low = 30 if kind == "W0" else 4
        length = 40 if kind == "W0" else (34 if kind == "W1" else 36)
        sample = samples[index]
        if kind == "W0":
            assert sample == 0
        for tick in range(1, length + 1):
            wire = 0 if sample == 0 and tick <= 8 else 1
            addr = STATUS
            if tick == 8:
                addr = RSR
            elif tick == 9 and opcode in (3, 4, 6):
                addr = CRC
            result = await step(dut, addr, wire=wire)

            if tick == 8:
                state[0] = (state[0] >> 1) | (sample << 7)
                assert result[0] == state[0]
                if opcode in (3, 4, 6):
                    state[1] = crc_step(state[1], sample)
            if tick == 9 and opcode in (3, 4, 6):
                assert result[0] == state[1]

            if tick == length:
                if index + 1 < len(kinds):
                    expected_pins = (1, 0)
                else:
                    expected_pins = (0, 1)
                assert (result[1], result[2]) == expected_pins
                assert ((result[0] >> 20) & 7) == ((index + 1) & 7)
                assert (result[0] & 1) == (index + 1 < len(kinds))
            elif tick < low:
                assert (result[1], result[2]) == (1, 0)
            else:
                assert (result[1], result[2]) == (0, 1)

    assert await peek(dut, RSR) == state[0]
    assert await peek(dut, CRC) == state[1]


@cocotb.test()
async def slot_bytes_crc_and_rx_fifo(dut):
    await start(dut)
    await wr(dut, CFG, cfg_value(1))
    state = [0, 0]

    await run_slots(dut, 2, 1, ["RD"], [1], state)
    assert ((await peek(dut, STATUS)) >> 7) & 1 == 1
    await run_slots(dut, 2, 0, ["W0"], [0], state)
    assert ((await peek(dut, STATUS)) >> 7) & 1 == 0

    for byte in (0x00, 0xFF, 0xA5, 0x3C):
        kinds = ["W1" if (byte >> i) & 1 else "W0" for i in range(8)]
        samples = [(byte >> i) & 1 for i in range(8)]
        await run_slots(dut, 3, byte, kinds, samples, state)

    await wr(dut, CRC, 0x1234)
    state[1] = 0
    assert await peek(dut, CRC) == 0

    received = (0x96, 0x01, 0xE3, 0x5A, 0xFF)
    for byte in received:
        samples = [(byte >> i) & 1 for i in range(8)]
        await run_slots(dut, 4, 0xAC, ["RD"] * 8, samples, state)
    assert ((await peek(dut, STATUS)) >> 16) & 7 == 4
    assert (await peek(dut, IFLAG)) & (1 << 8)
    for byte in received[:4]:
        assert await rd(dut, RXDATA) == byte
    assert await peek(dut, RXDATA) == 0
    assert ((await peek(dut, STATUS)) >> 16) & 7 == 0


@cocotb.test()
async def triplet_and_block(dut):
    await start(dut)
    await wr(dut, CFG, cfg_value(1))
    state = [0, 0]

    for first, second, arg in (
        (0, 0, 0), (0, 0, 1), (0, 1, 1),
        (1, 0, 0), (1, 1, 0),
    ):
        direction = 1 if first else (0 if second else arg)
        kinds = ["RD", "RD", "W1" if direction else "W0"]
        samples = [first, second, direction]
        await run_slots(dut, 5, arg, kinds, samples, state)
        status = await peek(dut, STATUS)
        assert ((status >> 7) & 1) == first
        assert ((status >> 8) & 1) == second
        assert ((status >> 9) & 1) == direction

    await wr(dut, BLEN, 1)
    await wr(dut, TXDATA, 0xA6)
    samples = [(0xA6 >> i) & 1 for i in range(8)]
    kinds = ["RD" if bit else "W0" for bit in samples]
    await run_slots(dut, 6, 0, kinds, samples, state)
    assert await peek(dut, BLEN) == 0
    assert ((await peek(dut, STATUS)) >> 12) & 7 == 0
    assert await rd(dut, RXDATA) == 0xA6

    await wr(dut, BLEN, 1)
    samples = [(0x69 >> i) & 1 for i in range(8)]
    await run_slots(dut, 6, 1, ["RD"] * 8, samples, state)
    assert await rd(dut, RXDATA) == 0x69

    await wr(dut, BLEN, 1)
    await run_slots(dut, 6, 3, ["RD"] * 8, [1] * 8, state)
    assert ((await peek(dut, STATUS)) >> 16) & 7 == 0


@cocotb.test()
async def reset_timing_and_detection(dut):
    await start(dut)
    await wr(dut, CFG, cfg_value(1))
    await wr(dut, DIVOD, 1)  # AUDIT FIX: DIVOD=1 (2 cycles/tick); with D=0 the own release reaches F only at the short sample edge

    for mode in ("none", "presence", "short"):
        result = await wr(dut, CMD, 1)
        assert (result[1], result[2]) == (0, 1)
        assert result[0] == 1
        for tick in range(1, 485):
            wire = 1
            if mode == "presence" and 298 <= tick <= 330:
                wire = 0
            if mode == "short" and 280 <= tick <= 305:
                wire = 0
            await step(dut, STATUS, wire=wire)  # AUDIT FIX: extra edge per tick, checks stay at tick-end edges
            result = await step(dut, STATUS, wire=wire)
            if tick < 10:
                expected = (0, 1)
            elif tick < 290:
                expected = (1, 0)
            else:
                expected = (0, 1)
            assert (result[1], result[2]) == expected
            if mode == "short" and tick == 293:
                assert (result[0] & 1) == 0
                assert result[0] & (1 << 6)
                assert not (result[0] & (1 << 5))
                break
            if tick < 484:
                assert result[0] & 1
            else:
                assert not (result[0] & 1)
            if tick == 324 and mode == "presence":
                assert result[0] & (1 << 5)
            if tick == 293 and mode != "short":
                assert not (result[0] & (1 << 6))
        for _ in range(8):
            await step(dut, wire=1)
        flags = await peek(dut, IFLAG)
        assert flags & 1
        if mode == "presence":
            assert flags & (1 << 1)
        if mode == "short":
            assert flags & (1 << 2)
        await clear_flags(dut)


@cocotb.test()
async def recovery_abort_and_pullups(dut):
    await start(dut)
    await wr(dut, CFG, cfg_value(1))
    await wr(dut, TMO, 2)
    for _ in range(5):
        await step(dut, wire=0)
    assert not ((await peek(dut, STATUS, 0) >> 4) & 1)
    result = await wr(dut, CMD, 0x102, wire=0)
    assert result[1:3] == (0, 1)
    status = await peek(dut, STATUS, 0)
    assert status & 1 and status & 2
    await step(dut, wire=0)
    status = await peek(dut, STATUS, 0)
    assert (status & 3) == 0
    assert (await peek(dut, IFLAG, 0)) & (1 << 3)

    for _ in range(5):
        await step(dut, wire=1)
    await clear_flags(dut)
    await wr(dut, TMO, 20)
    for _ in range(5):
        await step(dut, wire=0)
    await wr(dut, CMD, 0x102, wire=0)
    for _ in range(3):
        await step(dut, wire=0)
    for _ in range(4):
        result = await step(dut, wire=1)
    assert result[1:3] == (1, 0)
    await wr(dut, CMD, 0x77AA)
    assert await peek(dut, CMD) == 0x770A
    status = await peek(dut, STATUS)
    assert not (status & 7)
    flags = await peek(dut, IFLAG)
    assert flags & (1 << 4)
    assert not (flags & 1)

    await clear_flags(dut)
    await wr(dut, CFG, cfg_value(1 | 4))
    result = await wr(dut, CMD, 0x102)
    assert result[1:3] == (1, 0)
    for _ in range(36):
        result = await step(dut)
    assert result[3] == 1
    assert result[1:3] == (0, 1)
    assert (result[0] & 9) == 8
    assert await peek(dut, CFG) == 5
    await wr(dut, CMD, 0x0A)
    assert await peek(dut, CFG) == 1
    assert (await step(dut))[3] == 0

    await wr(dut, CFG, cfg_value(1 | 8))
    result = await step(dut)
    assert result[1:3] == (1, 0)
    await wr(dut, CFG, cfg_value(1))
    for _ in range(5):
        await step(dut)

    await wr(dut, CFG, cfg_value(1 | 2))
    await wr(dut, CMD, 0x102)
    active_ticks = 0
    for tick in range(1, 37):
        result = await step(dut)
        if result[1:3] == (1, 1):
            active_ticks += 1
            assert 5 <= tick < 36
    assert active_ticks == 1


@cocotb.test()
async def block_stall_and_rejections(dut):
    await start(dut)
    await wr(dut, CFG, cfg_value(1))
    await wr(dut, CMD, 6)
    assert (await peek(dut, IFLAG)) & (1 << 5)
    await clear_flags(dut)

    await wr(dut, BLEN, 1)
    result = await wr(dut, CMD, 6)
    assert result[1:3] == (0, 1)
    status = await peek(dut, STATUS)
    assert (status & 5) == 5
    assert (await peek(dut, IFLAG)) & (1 << 12)

    await wr(dut, CFG, cfg_value(0))
    assert (await peek(dut, IFLAG)) & (1 << 6)
    assert await peek(dut, CFG) == 1
    await wr(dut, CMD, 0x1232)
    assert await peek(dut, CMD) == 6
    assert (await peek(dut, IFLAG)) & (1 << 5)

    await wr(dut, TXDATA, 0xFF)
    result = await step(dut)
    assert result[1:3] == (1, 0)
    assert (result[0] & 5) == 1
    for _ in range(8 * 36):
        result = await step(dut)
    assert not (result[0] & 1)
    assert await peek(dut, BLEN) == 0
    assert await rd(dut, RXDATA) == 0xFF
