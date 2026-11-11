import cocotb
from cocotb.triggers import Timer


async def step(dut):
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    dut.PCLK.value = 0
    await Timer(1, unit="ns")


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    await step(dut)
    await step(dut)
    dut.PRESETn.value = 1
    await step(dut)


async def write(dut, addr, value):
    dut.PADDR.value = addr
    dut.PWDATA.value = value
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")


async def peek(dut, addr):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def read(dut, addr):
    dut.PADDR.value = addr
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    await Timer(1, unit="ns")
    return value


async def wait_state(dut, state, limit=5000):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 4
    await Timer(1, unit="ns")
    for unused in range(limit):
        status = int(dut.PRDATA.value)
        if ((status >> 8) & 7) == state:
            return status
        await step(dut)
    assert False, "frame engine did not reach the expected state"


async def wait_idle(dut, limit=10000):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 4
    await Timer(1, unit="ns")
    for unused in range(limit):
        if (int(dut.PRDATA.value) & 1) == 0:
            return
        await step(dut)
    assert False, "operation did not finish"


@cocotb.test()
async def registers_and_interrupts(dut):
    await reset(dut)
    defaults = [
        (0x00, 0), (0x04, 0x05000000), (0x08, 3),
        (0x0c, 0x00030101), (0x10, 0), (0x14, 0),
        (0x18, 0), (0x1c, 0), (0x20, 0), (0x24, 0),
        (0x28, 0), (0x2c, 0), (0x30, 0x00100005),
        (0x34, 0x0f), (0x38, 0), (0x3c, 6), (0x40, 0),
        (0x44, 0x10), (0x48, 0), (0x4c, 0), (0xffc, 0),
    ]
    for addr, value in defaults:
        assert await peek(dut, addr) == value

    # Read data is independent of the APB controls and the high/low address bits.
    dut.PADDR.value = 0xabc0000b
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 3
    dut.PSEL.value = 0
    dut.PENABLE.value = 0

    fields = [
        (0x08, 0x000003ff),
        (0x0c, 0x00ff0f0f),
        (0x14, 0xffffffff),
        (0x18, 0x0000ffff),
        (0x28, 0x000f0f0f),
        (0x30, 0x00ff07ff),
        (0x34, 0xffff01ff),
        (0x3c, 0x000000ff),
        (0x40, 0x0000003f),
    ]
    for addr, mask in fields:
        await write(dut, addr, 0xffffffff)
        assert await peek(dut, addr) == mask
        await write(dut, addr + 0x1001, 0x5aa59669)
        assert await peek(dut, addr) == (0x5aa59669 & mask)

    await write(dut, 0x00, 0xfffff8f8)
    assert await peek(dut, 0x00) == 0
    await write(dut, 0x10, 0x12345)
    assert await peek(dut, 0x10) == 0
    assert await peek(dut, 0x2c) == 2
    assert (await peek(dut, 0x44) & 2) != 0
    await write(dut, 0x2c, 2)
    assert await peek(dut, 0x2c) == 0

    # Level interrupts cannot be cleared by writing RIS.
    await write(dut, 0x28, 0)
    await write(dut, 0x40, 0)
    await step(dut)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x40, 0x10)
    assert await peek(dut, 0x48) == 0x10
    assert int(dut.IRQ.value) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x44, 0x3f)
    assert await peek(dut, 0x44) == 0x10
    await write(dut, 0x20, 0x81)
    assert await peek(dut, 0x44) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def fifo_errors_and_thresholds(dut):
    await reset(dut)
    await write(dut, 0x28, (2 << 8) | 3)
    assert await peek(dut, 0x44) == 0x10
    for i in range(8):
        await write(dut, 0x20, 0x90 + i)
        status = await peek(dut, 4)
        assert ((status >> 16) & 15) == i + 1
        assert bool(status & (1 << 25)) == (i == 7)
        assert bool((await peek(dut, 0x44)) & 0x10) == (i + 1 <= 3)
    await write(dut, 0x20, 0x55)
    assert await peek(dut, 0x2c) == 4
    assert await peek(dut, 0x20) == 0
    assert await read(dut, 0x24) == 0
    assert await peek(dut, 0x2c) == 12
    await write(dut, 0x2c, 4)
    assert await peek(dut, 0x2c) == 8
    await write(dut, 0x2c, 8)
    assert await peek(dut, 0x2c) == 0
    await write(dut, 0, 0x600)
    status = await peek(dut, 4)
    assert ((status >> 16) & 0xff) == 0
    assert (status & 0x0f000000) == 0x05000000
    assert await peek(dut, 0) == 0


def check_frame_state(dut, state, phase, txlevel, rxlevel, cpol, bit):
    status = int(dut.PRDATA.value)
    assert (status & 1) == 1
    assert ((status >> 4) & 7) == 2
    assert ((status >> 8) & 7) == state
    assert ((status >> 12) & 3) == phase
    assert ((status >> 16) & 15) == txlevel
    assert ((status >> 20) & 15) == rxlevel
    assert ((status >> 1) & 1) == 1
    assert int(dut.cs_n_o.value) == 0
    expected_sck = 0 if state == 2 else 1 if state == 3 else cpol
    assert int(dut.sck_o.value) == expected_sck
    assert int(dut.mosi_o.value) == bit


@cocotb.test()
async def precise_command_frames(dut):
    # cpol, divider, sample delay, setup, hold, address length, dummy,
    # direction, length, constant MISO
    cases = [
        (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
        (1, 1, 0, 2, 3, 1, 3, 1, 3, 0),
        (0, 2, 1, 1, 0, 2, 15, 0, 3, 1),
        (1, 0, 3, 0, 1, 3, 1, 1, 1, 1),
        (0, 3, 2, 3, 2, 1, 0, 0, 2, 0),
        (1, 1, 3, 1, 1, 2, 7, 1, 2, 0),
    ]
    address = 0xa5c3196e
    opcode = 0x96
    data = [0x81, 0x3c, 0xe7]
    for cpol, div, sdly, setup, hold, alen, dummy, direction, length, miso in cases:
        await reset(dut)
        dut.miso_i.value = miso
        await write(dut, 0, 1 | (cpol << 1))
        await write(dut, 8, div | (sdly << 8))
        await write(dut, 0x0c, setup | (hold << 8) | (3 << 16))
        await write(dut, 0x14, address)
        await write(dut, 0x18, length)
        if direction:
            for value in data[:length]:
                await write(dut, 0x20, value)
        command = opcode | (alen << 8) | (dummy << 10) | (direction << 14)
        await write(dut, 0x10, command)
        assert await peek(dut, 0x10) == command
        assert await peek(dut, 4) & 1
        await step(dut)

        bits = []
        for i in range(7, -1, -1):
            bits.append((0, (opcode >> i) & 1, False, False))
        if alen == 1 or alen == 2:
            width = 24 if alen == 1 else 32
            for i in range(width - 1, -1, -1):
                bits.append((1, (address >> i) & 1, False, False))
        for unused in range(dummy):
            bits.append((2, 0, False, False))
        for byte_index in range(length):
            for i in range(7, -1, -1):
                value = ((data[byte_index] >> i) & 1) if direction else 0
                bits.append((3, value, i == 0, i == 7))

        txlevel = length if direction else 0
        rxlevel = 0
        remain = length
        dut.PADDR.value = 4
        await Timer(1, unit="ns")
        for unused in range(setup + 1):
            check_frame_state(dut, 1, 0, txlevel, rxlevel, cpol, 0)
            await step(dut)

        for index in range(len(bits)):
            phase, bit, byte_end, byte_start = bits[index]
            for unused in range(div + 1):
                check_frame_state(dut, 2, phase, txlevel, rxlevel, cpol, bit)
                await step(dut)
            for unused in range(div + 1):
                check_frame_state(dut, 3, phase, txlevel, rxlevel, cpol, bit)
                await step(dut)
            if phase == 3 and byte_end:
                remain -= 1
                if not direction:
                    rxlevel += 1
            if index + 1 < len(bits):
                next_phase, next_bit, next_end, next_start = bits[index + 1]
                if next_phase == 3 and next_start and direction:
                    txlevel -= 1

        for unused in range(hold + 1):
            check_frame_state(dut, 6, bits[-1][0], txlevel, rxlevel, cpol, 0)
            await step(dut)
        assert int(dut.cs_n_o.value) == 1
        assert (await peek(dut, 4) & 1) == 0
        assert await peek(dut, 0x1c) == remain
        assert (await peek(dut, 0x44) & 1) == 0
        await step(dut)
        assert (await peek(dut, 0x44) & 1) == 1
        assert await peek(dut, 0x2c) == 0
        if not direction:
            for unused in range(length):
                assert await read(dut, 0x24) == (0xff if miso else 0)
            assert await peek(dut, 0x24) == 0


@cocotb.test()
async def tx_stall_start_level_and_abort(dut):
    await reset(dut)
    await write(dut, 0, 1)
    await write(dut, 8, 0)
    await write(dut, 0x0c, 0)
    await write(dut, 0x28, 2 << 16)
    await write(dut, 0x18, 2)
    await write(dut, 0x10, 0x4002)
    for unused in range(12):
        await step(dut)
        assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x20, 0x12)
    for unused in range(6):
        await step(dut)
        assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x20, 0x34)
    await wait_idle(dut)
    await step(dut)
    assert (await peek(dut, 0x44) & 1) == 1
    assert await peek(dut, 0x1c) == 0

    # Empty FIFO stalls without an error and resumes on a later push.
    await write(dut, 0x44, 0x3f)
    await write(dut, 0x28, 0)
    await write(dut, 0x18, 1)
    await write(dut, 0x10, 0x40a2)
    status = await wait_state(dut, 4)
    assert ((status >> 12) & 3) == 3
    assert await peek(dut, 0x1c) == 1
    for unused in range(10):
        await step(dut)
        assert int(dut.cs_n_o.value) == 0
    assert await peek(dut, 0x2c) == 0
    await write(dut, 0x20, 0xd3)
    await wait_idle(dut)
    await step(dut)
    assert (await peek(dut, 0x44) & 1) == 1

    # A busy command write is rejected; disabling does not end the operation.
    await write(dut, 0x44, 0x3f)
    await write(dut, 0x10, 0x40b4)
    await wait_state(dut, 4)
    await write(dut, 0, 0)
    await write(dut, 0x10, 0x77)
    assert await peek(dut, 0x10) == 0x40b4
    assert (await peek(dut, 0x2c) & 3) == 3
    assert (await peek(dut, 4) & 1) == 1
    await write(dut, 0, 0x100)
    await wait_idle(dut)
    await step(dut)
    assert (await peek(dut, 0x44) & 8) == 8
    assert await peek(dut, 0x1c) == 1

    # NOSTALL turns the same condition into an error and an abort.
    await write(dut, 0x2c, 0x3f)
    await write(dut, 0x44, 0x3f)
    await write(dut, 0, 5)
    await write(dut, 0x10, 0x40c5)
    await wait_idle(dut)
    await step(dut)
    assert (await peek(dut, 0x2c) & 0x10) == 0x10
    assert (await peek(dut, 0x44) & 0x0b) == 0x0a


@cocotb.test()
async def rx_full_stall_and_overrun(dut):
    for nostall in (0, 1):
        await reset(dut)
        dut.miso_i.value = 1
        await write(dut, 0, 1 | (nostall << 2))
        await write(dut, 8, 0)
        await write(dut, 0x0c, 0)
        await write(dut, 0x28, 3 << 8)
        await write(dut, 0x18, 9)
        await write(dut, 0x10, 0x03)
        await wait_state(dut, 5)
        status = await peek(dut, 4)
        assert ((status >> 20) & 15) == 8
        assert status & (1 << 27)
        assert await peek(dut, 0x1c) == 1
        assert (await peek(dut, 0x44) & 0x20) == 0x20
        if nostall:
            await wait_idle(dut)
            await step(dut)
            assert (await peek(dut, 0x2c) & 0x20) == 0x20
            assert (await peek(dut, 0x44) & 8) == 8
            assert await peek(dut, 0x1c) == 1
        else:
            for unused in range(5):
                await step(dut)
                assert int(dut.cs_n_o.value) == 0
            assert await read(dut, 0x24) == 0xff
            await wait_idle(dut)
            await step(dut)
            assert await peek(dut, 0x1c) == 0
            assert await peek(dut, 0x2c) == 0
            assert (await peek(dut, 0x44) & 1) == 1
        for unused in range(8):
            assert await read(dut, 0x24) == 0xff
        assert await peek(dut, 0x24) == 0
        assert (await peek(dut, 0x44) & 0x20) == 0


@cocotb.test()
async def wren_and_poll_frames(dut):
    await reset(dut)
    await write(dut, 0, 1)
    await write(dut, 8, 0)
    await write(dut, 0x0c, 2 << 16)
    await write(dut, 0x3c, 0x9a)
    await write(dut, 0x30, 0x070000 | 0x0200 | 0x35)
    await write(dut, 0x34, 0)
    await write(dut, 0x18, 0)
    await write(dut, 0x10, 0x180a6)

    dut.PADDR.value = 4
    await Timer(1, unit="ns")
    frames = []
    current = []
    previous_state = 0
    previous_cs = 1
    for unused in range(5000):
        status = int(dut.PRDATA.value)
        state = (status >> 8) & 7
        cs = int(dut.cs_n_o.value)
        if cs == 0 and state == 2 and previous_state != 2:
            current.append(int(dut.mosi_o.value))
        if previous_cs == 0 and cs == 1:
            frames.append(current)
            current = []
        previous_state = state
        previous_cs = cs
        if (status & 1) == 0:
            break
        await step(dut)
    else:
        assert False, "polling operation did not finish"

    def byte_bits(value):
        return [(value >> i) & 1 for i in range(7, -1, -1)]

    assert frames == [
        byte_bits(0x9a),
        byte_bits(0xa6),
        byte_bits(0x35) + [0] * 8,
    ]
    await step(dut)
    assert (await peek(dut, 0x44) & 1) == 1
    assert await peek(dut, 0x38) == 0x00000100
    assert ((await peek(dut, 4) >> 20) & 15) == 0
    assert await peek(dut, 0x2c) == 0


@cocotb.test()
async def poll_timeout_and_success_priority(dut):
    # TOSEL counts evaluations. A busy status requires two evaluations to
    # exhaust a timeout of two; a clear status wins even on the last one.
    for miso, timeout, expected_count, interrupt in (
        (1, 2, 2, 4),
        (0, 1, 1, 1),
    ):
        await reset(dut)
        dut.miso_i.value = miso
        await write(dut, 0, 1)
        await write(dut, 8, 0)
        await write(dut, 0x0c, 0)
        await write(dut, 0x30, 0x05)
        await write(dut, 0x34, (timeout << 16) | 0x100)
        await write(dut, 0x18, 0)
        await write(dut, 0x10, 0x8003)
        await wait_idle(dut)
        await step(dut)
        pollstat = await peek(dut, 0x38)
        assert (pollstat & 0xff) == (0xff if miso else 0)
        assert ((pollstat >> 8) & 0xff) == expected_count
        assert (pollstat >> 16) == 0
        assert (await peek(dut, 4) & 0x80) == 0x80
        assert (await peek(dut, 0x44) & 0x0d) == interrupt
        assert await peek(dut, 0x2c) == 0
