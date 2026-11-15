import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CTRL = 0x00
CMD = 0x04
FMT = 0x08
FRAME = 0x0C
SLOTEN = 0x10
MUTE = 0x14
WMARK = 0x18
STATUS = 0x1C
LEVEL = 0x20
TXDATA = 0x24
RXDATA = 0x28
RIS = 0x2C
IE = 0x30
MIS = 0x34
ID = 0x38


async def start(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    dut.PRESETn.value = 0
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def reset_again(dut):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    dut.PRESETn.value = 0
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
    await Timer(1, unit="ns")
    setup_value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    assert value == setup_value
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def bit_tick(dut, fs, data=0):
    # All bit-clock edges occur at PCLK falling edges, with at least
    # three PCLK periods in each half of the bit-clock cycle.
    await FallingEdge(dut.PCLK)
    dut.fs_i.value = fs
    dut.sd_i.value = data
    for unused in range(3):
        await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    for unused in range(3):
        await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    await Timer(1, unit="ns")
    return int(dut.sd_oe.value), int(dut.sd_o.value)


@cocotb.test()
async def registers_and_fifo(dut):
    await start(dut)
    expected = {
        RIS: 1,  # AUDIT FIX: read RIS first, before default CLKTO=32 expires with bclk idle
        CTRL: 0x2000,
        CMD: 0,
        FMT: 0x0F0F0102,
        FRAME: 0x1F,
        SLOTEN: 0x0303,
        MUTE: 0,
        WMARK: 0x0404,
        STATUS: 0,
        LEVEL: 0,
        TXDATA: 0,
        RXDATA: 0,
        IE: 0,
        MIS: 0,
        ID: 0x49325331,
    }
    for addr in expected:
        assert await read(dut, addr) == expected[addr], addr
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1

    await write(dut, CTRL, 0)
    await write(dut, RIS, 0x100)  # AUDIT FIX: clear CLKLOSS that set (CLKTO=32, bclk idle) during the 15 default reads
    await write(dut, FMT, 0xFFFFFFFF)
    assert await read(dut, FMT) == 0x1F1F077F
    await write(dut, FRAME, 0xABCDEF76)
    assert await read(dut, FRAME) == 0x76
    await write(dut, MUTE, 0xA5C37E19)
    assert await read(dut, MUTE) == 0xA5C37E19
    await write(dut, WMARK, 0xFFFFFFFF)
    assert await read(dut, WMARK) == 0xF0F
    await write(dut, IE, 0xFFFFFFFF)
    assert await read(dut, IE) == 0x3FF
    assert await read(dut, RIS) == 1
    assert await read(dut, MIS) == 1
    assert int(dut.IRQ.value) == 1

    # Upper address bits and the byte offset do not participate in decode.
    await write(dut, 0xABCD0000 | WMARK | 3, 0x00000102)
    assert await read(dut, 0x12345000 | WMARK | 1) == 0x102
    assert await read(dut, 0xFFFFF03F) == 0
    await write(dut, ID, 0)
    await write(dut, LEVEL, 0xFFFFFFFF)
    await write(dut, RXDATA, 0xFFFFFFFF)
    assert await read(dut, ID) == 0x49325331
    assert await read(dut, LEVEL) == 0

    # Format registers cannot be written while enabled, even if the
    # bit clock is stopped and the engine has not yet seen EN.
    await write(dut, CTRL, 1)
    await write(dut, FMT, 0)
    await write(dut, FRAME, 0)
    await write(dut, MUTE, 0)
    assert await read(dut, FMT) == 0x1F1F077F
    assert await read(dut, FRAME) == 0x76
    assert await read(dut, MUTE) == 0xA5C37E19
    await write(dut, CTRL, 0)

    await write(dut, WMARK, 0x0102)
    for i in range(8):
        await write(dut, TXDATA, 0x10000000 + i)
        assert await read(dut, LEVEL) == i + 1
        raw = await read(dut, RIS)
        assert (raw & 1) == (1 if i + 1 <= 2 else 0)
        assert (raw & 2) == 0
    await write(dut, TXDATA, 0xDEADBEEF)
    assert await read(dut, LEVEL) == 8
    assert (await read(dut, RIS) & 0x200) != 0
    assert (await read(dut, MIS) & 0x200) != 0
    await write(dut, RIS, 0x203)
    assert (await read(dut, RIS) & 0x200) == 0
    assert await read(dut, LEVEL) == 8

    await write(dut, CMD, 1)
    assert await read(dut, LEVEL) == 0
    assert (await read(dut, RIS) & 1) == 1
    await write(dut, WMARK, 0)
    assert (await read(dut, RIS) & 3) == 3
    await write(dut, RIS, 3)
    assert (await read(dut, RIS) & 3) == 3
    await write(dut, IE, 0)
    assert await read(dut, MIS) == 0
    assert int(dut.IRQ.value) == 0
    assert await read(dut, RXDATA) == 0

    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PADDR.value = ID
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0


@cocotb.test()
async def pending_and_soft_reset(dut):
    await start(dut)
    await write(dut, CTRL, 0)
    await write(dut, SLOTEN, 0xA55A)
    assert (await read(dut, STATUS) & 0x1000) != 0
    await write(dut, SLOTEN, 0x1234)
    assert await read(dut, SLOTEN) == 0xA55A
    for unused in range(7):
        await bit_tick(dut, 0)
    assert (await read(dut, STATUS) & 0x1000) == 0
    await write(dut, SLOTEN, 0x1234)
    assert await read(dut, SLOTEN) == 0x1234
    assert (await read(dut, STATUS) & 0x1000) != 0

    await write(dut, FMT, 0x12340567)
    await write(dut, FRAME, 0x48)
    await write(dut, MUTE, 0x87654321)
    await write(dut, WMARK, 0x309)
    await write(dut, IE, 0x3FF)
    await write(dut, CTRL, 0x00000003)
    for i in range(8):
        await write(dut, TXDATA, i)
    await write(dut, TXDATA, 9)
    assert (await read(dut, RIS) & 0x200) != 0

    # SRST works without any bit-clock edge and preserves configuration.
    await write(dut, CMD, 4)
    assert await read(dut, CTRL) == 2
    assert await read(dut, LEVEL) == 0
    assert (await read(dut, STATUS) & 0x1FFF) == 0
    assert (await read(dut, RIS) & 0x3FC) == 0
    assert await read(dut, FMT) == (0x12340567 & 0x1F1F077F)
    assert await read(dut, FRAME) == 0x48
    assert await read(dut, SLOTEN) == 0x1234
    assert await read(dut, MUTE) == 0x87654321
    assert await read(dut, WMARK) == 0x309
    assert await read(dut, IE) == 0x3FF
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0


@cocotb.test()
async def clock_loss_timing(dut):
    await start(dut)
    await write(dut, CTRL, 5 << 8)

    # Select STATUS without making a read access. A transition at the
    # following falling edge is seen on the third subsequent PCLK edge.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    dut.bclk_i.value = 1
    for n in range(1, 10):
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        lost = (int(dut.PRDATA.value) >> 13) & 1
        if 3 <= n <= 8:
            assert lost == 0, n
        if n == 9:
            assert lost == 1
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    for n in range(1, 4):
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        lost = (int(dut.PRDATA.value) >> 13) & 1
        assert lost == (1 if n < 3 else 0), n
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert (await read(dut, RIS) & 0x100) != 0
    await write(dut, CTRL, 0)
    await write(dut, RIS, 0x100)
    assert (await read(dut, RIS) & 0x100) == 0
    assert (await read(dut, STATUS) & 0x2000) == 0


@cocotb.test()
async def frame_sync_recovery(dut):
    await start(dut)
    await write(dut, CTRL, 0)
    # TDM pulse, D=1, frame length 8, no enabled slots.
    await write(dut, FMT, 0x03030103)
    await write(dut, FRAME, 7)
    await write(dut, SLOTEN, 0)
    for unused in range(7):
        await bit_tick(dut, 0)
    await write(dut, CTRL, 1)
    for unused in range(6):
        await bit_tick(dut, 0)
    assert (await read(dut, STATUS) & 3) == 1

    await bit_tick(dut, 1)
    assert (await read(dut, STATUS) & 3) == 2
    for unused in range(7):
        await bit_tick(dut, 0)
    await bit_tick(dut, 1)
    status = await read(dut, STATUS)
    assert (status & 7) == 7
    assert (await read(dut, RIS) & 0x80) != 0

    # One missing event enters flywheel; an event away from the
    # expected position is late and forces reacquisition.
    for unused in range(7):
        await bit_tick(dut, 0)
    await bit_tick(dut, 0)
    status = await read(dut, STATUS)
    assert (status & 0xF) == 0xF
    assert (await read(dut, RIS) & 0x40) != 0
    await bit_tick(dut, 1)
    assert (await read(dut, STATUS) & 0xF) == 2
    assert (await read(dut, RIS) & 0x20) != 0

    for unused in range(7):
        await bit_tick(dut, 0)
    await bit_tick(dut, 1)
    assert (await read(dut, STATUS) & 7) == 7
    await bit_tick(dut, 0)
    await bit_tick(dut, 1)
    assert (await read(dut, STATUS) & 3) == 2
    assert (await read(dut, RIS) & 0x10) != 0
    await write(dut, RIS, 0xF0)
    assert (await read(dut, RIS) & 0xF0) == 0


@cocotb.test()
async def tdm_serial_words(dut):
    await start(dut)
    tx_words = [1, 5, 6, 3]
    rx_words = [5, 2, 7, 4]

    for case in range(4):
        if case != 0:
            await reset_again(dut)
        lsb = case & 1
        sext = (case >> 1) & 1
        polarity = case & 1
        level_shape = (case >> 1) & 1
        inactive = polarity
        active = 1 - polarity

        await write(dut, CTRL, 0)
        # Two four-bit slots in an eight-bit frame; each word has
        # three data bits and one padding bit.
        fmt = 1 | 2 | (1 << 8) | (3 << 16) | (2 << 24)
        fmt |= polarity << 2
        fmt |= level_shape << 3
        fmt |= lsb << 4
        fmt |= sext << 5
        await write(dut, FMT, fmt)
        await write(dut, FRAME, 7)
        for word in tx_words:
            await write(dut, TXDATA, word)
        await write(dut, CTRL, 1)
        for unused in range(7):
            await bit_tick(dut, inactive)

        observed = []
        # Event 0 enters LOCK, event 8 enters RUN and decides the
        # first bit of the first transferred frame.
        for edge in range(25):
            fs = active if edge % 8 == 0 else inactive
            data = 0
            if 9 <= edge <= 24:
                index = edge - 9
                slot = index // 4
                j = index % 4
                if j < 3:
                    bit = j if lsb else 2 - j
                    data = (rx_words[slot] >> bit) & 1
            oe, out = await bit_tick(dut, fs, data)
            if 8 <= edge < 24:
                observed.append((oe, out))

        expected = []
        for word in tx_words:
            for j in range(4):
                if j < 3:
                    bit = j if lsb else 2 - j
                    expected.append((1, (word >> bit) & 1))
                else:
                    expected.append((1, 0))
        assert observed == expected, (case, observed, expected)
        assert await read(dut, LEVEL) == 0x400
        assert (await read(dut, RIS) & 0x84) == 0x84

        for word in rx_words:
            expected_word = word
            if sext and (word & 4):
                expected_word |= 0xFFFFFFF8
            assert await read(dut, RXDATA) == expected_word
        assert await read(dut, LEVEL) == 0
        assert await read(dut, RXDATA) == 0
