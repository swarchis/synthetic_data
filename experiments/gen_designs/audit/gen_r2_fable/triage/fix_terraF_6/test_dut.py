import cocotb
from cocotb.triggers import Timer


async def tick(dut):
    await Timer(1, unit="ns")
    dut.PCLK.value = 1
    await Timer(2, unit="ns")
    dut.PCLK.value = 0
    await Timer(2, unit="ns")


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
    await tick(dut)
    await tick(dut)
    dut.PRESETn.value = 1
    await Timer(1, unit="ns")


async def write(dut, addr, data):
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await tick(dut)
    dut.PENABLE.value = 1
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def read(dut, addr):
    dut.PADDR.value = addr
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await tick(dut)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def wait_idle(dut, limit=10000):
    dut.PADDR.value = 4
    for unused in range(limit):
        await Timer(1, unit="ns")
        if not (int(dut.PRDATA.value) & 1):
            return
        await tick(dut)
    assert False, "operation did not finish"


def bits(value, width):
    return [(value >> n) & 1 for n in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_fifos_interrupts(dut):
    await reset(dut)
    defaults = {
        0x00: 0, 0x04: 0x05000000, 0x08: 3,
        0x0c: 0x00030101, 0x10: 0, 0x14: 0,
        0x18: 0, 0x1c: 0, 0x20: 0, 0x24: 0,
        0x28: 0, 0x2c: 0, 0x30: 0x00100005,
        0x34: 15, 0x38: 0, 0x3c: 6, 0x40: 0,
        0x44: 0x10, 0x48: 0,
    }
    for addr, expected in defaults.items():
        assert await peek(dut, addr) == expected, hex(addr)
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0

    masks = {
        0x08: 0x3ff, 0x0c: 0xff0f0f, 0x14: 0xffffffff,
        0x18: 0xffff, 0x28: 0x0f0f0f, 0x30: 0xff07ff,
        0x34: 0xffff01ff, 0x3c: 0xff, 0x40: 0x3f,
    }
    for addr, mask in masks.items():
        await write(dut, addr, 0xffffffff)
        assert await peek(dut, addr) == mask, hex(addr)
        await write(dut, addr, 0xa5963c69)
        assert await peek(dut, addr) == (0xa5963c69 & mask), hex(addr)

    await write(dut, 0x40, 0)
    await write(dut, 0x28, 0)
    await write(dut, 0x14, 0x12345678)
    assert await peek(dut, 0xabc01017) == 0x12345678
    await write(dut, 0xff001017, 0x87654321)
    assert await peek(dut, 0x14) == 0x87654321
    await write(dut, 0x4c, 0xffffffff)
    assert await peek(dut, 0x4c) == 0
    assert await peek(dut, 0xffc) == 0
    await write(dut, 0x04, 0xffffffff)
    assert await peek(dut, 0x04) == 0x05000000

    # CMD writes are rejected when disabled.
    await write(dut, 0x10, 0x12345)
    assert await peek(dut, 0x10) == 0
    assert await peek(dut, 0x2c) == 2
    assert (await peek(dut, 0x44) & 2) == 2
    await write(dut, 0x2c, 2)
    assert await peek(dut, 0x2c) == 0

    # IRQ samples MIS at each edge rather than following it combinationally.
    await write(dut, 0x40, 0x10)
    assert await peek(dut, 0x48) == 0x10
    assert int(dut.IRQ.value) == 0
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x40, 0)
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0

    for i in range(8):
        await write(dut, 0x20, 0x100 + i)
        status = await peek(dut, 4)
        assert ((status >> 16) & 15) == i + 1
    status = await peek(dut, 4)
    assert status & (1 << 25)
    assert not (status & (1 << 24))
    assert await peek(dut, 0x20) == 0
    await write(dut, 0x20, 0xaa)
    assert await peek(dut, 0x2c) == 4
    await write(dut, 0x28, 8)
    assert (await peek(dut, 0x44) & 0x10) != 0
    await write(dut, 0x44, 0x3f)
    assert (await peek(dut, 0x44) & 0x12) == 0x12
    await write(dut, 0x2c, 4)
    assert await peek(dut, 0x2c) == 0

    assert await read(dut, 0x24) == 0
    assert await peek(dut, 0x2c) == 8
    await write(dut, 0x2c, 8)
    await write(dut, 0x00, 0x600)
    assert await peek(dut, 0x00) == 0
    assert await peek(dut, 0x04) == 0x05000000

    # Reset is asynchronous, including FIFO and interrupt state.
    await write(dut, 0x20, 0x55)
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 4) == 0x05000000


async def exact_frame(dut, cpol, div, setup, hold, desel,
                      opcode, addrlen, address, dummy, payload):
    await write(dut, 0x00, 1 | (cpol << 1) | 0x600)
    await write(dut, 0x08, div)
    await write(dut, 0x0c, setup | (hold << 8) | (desel << 16))
    await write(dut, 0x28, 0)
    await write(dut, 0x14, address)
    await write(dut, 0x18, len(payload))
    await write(dut, 0x44, 0x0d)
    for byte in payload:
        await write(dut, 0x20, byte)

    cmd = opcode | (addrlen << 8) | (dummy << 10)
    if payload:
        cmd |= 1 << 14
    await write(dut, 0x10, cmd)
    assert await peek(dut, 0x10) == cmd
    status = await peek(dut, 4)
    assert (status & 0x71) == 0x21
    assert int(dut.cs_n_o.value) == 1

    fields = [(0, bits(opcode, 8), len(payload))]
    if addrlen == 1:
        fields.append((1, bits(address & 0xffffff, 24), len(payload)))
    elif addrlen == 2:
        fields.append((1, bits(address, 32), len(payload)))
    if dummy:
        fields.append((2, [0] * dummy, len(payload)))
    for index, byte in enumerate(payload):
        fields.append((3, bits(byte, 8), len(payload) - index))

    expected = []
    for unused in range(setup + 1):
        expected.append((1, 0, 0, len(payload)))
    for phase, field_bits, remain in fields:
        for bit in field_bits:
            for unused in range(div + 1):
                expected.append((2, phase, bit, remain))
            for unused in range(div + 1):
                expected.append((3, phase, bit, remain))
    last_phase = fields[-1][0]
    for unused in range(hold + 1):
        expected.append((6, last_phase, 0, 0))

    for index, item in enumerate(expected):
        await tick(dut)
        state, phase, mosi, remain = item
        status = await peek(dut, 4)
        assert (status & 1) == 1, index
        assert ((status >> 4) & 7) == 2, index
        assert ((status >> 8) & 7) == state, index
        assert ((status >> 12) & 3) == phase, index
        assert int(dut.cs_n_o.value) == 0, index
        expected_sck = 0 if state == 2 else 1 if state == 3 else cpol
        assert int(dut.sck_o.value) == expected_sck, index
        assert int(dut.mosi_o.value) == mosi, index
        assert await peek(dut, 0x1c) == remain, index

    await tick(dut)
    status = await peek(dut, 4)
    assert (status & 1) == 0
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 3) == last_phase
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == cpol
    assert int(dut.mosi_o.value) == 0
    assert bool(status & 4) == bool(desel)
    assert not (await peek(dut, 0x44) & 1)
    await tick(dut)
    assert await peek(dut, 0x44) & 1
    for unused in range(desel + 2):
        await tick(dut)
    assert not (await peek(dut, 4) & 4)
    assert ((await peek(dut, 4) >> 16) & 15) == 0


@cocotb.test()
async def serial_frames_and_timing(dut):
    await reset(dut)
    await exact_frame(dut, 0, 0, 0, 0, 0, 0xa5, 0, 0, 0, [])
    await exact_frame(dut, 1, 1, 2, 3, 4, 0x96, 1,
                      0x91a2b3c4, 5, [0x12, 0xe7, 0x80])
    await exact_frame(dut, 0, 2, 1, 0, 2, 0x3c, 2,
                      0xd7284be1, 1, [0x55, 0xaa])
    # Reserved address length behaves like no address.
    await exact_frame(dut, 1, 0, 0, 1, 1, 0x69, 3,
                      0xffffffff, 15, [])


@cocotb.test()
async def receive_fifo_and_stall(dut):
    await reset(dut)
    data = [0x96, 0x01, 0xe3, 0x5a, 0x80, 0x7f, 0x24, 0xdb, 0x4d]
    for sdly in range(4):
        await write(dut, 0x00, 0x601)
        await write(dut, 0x08, 5 | (sdly << 8))
        await write(dut, 0x0c, 0)
        await write(dut, 0x28, 0)
        await write(dut, 0x18, len(data))
        await write(dut, 0x2c, 0x3f)
        await write(dut, 0x44, 0x0d)
        await write(dut, 0x10, 0x03)

        dut.PADDR.value = 4
        previous_state = 0
        bit_index = 0
        stalled = False
        for unused in range(10000):
            await tick(dut)
            await Timer(1, unit="ns")
            status = int(dut.PRDATA.value)
            state = (status >> 8) & 7
            phase = (status >> 12) & 3
            if state == 2 and previous_state != 2 and phase == 3:
                assert bit_index < len(data) * 8
                byte = data[bit_index // 8]
                dut.miso_i.value = (byte >> (7 - bit_index % 8)) & 1
                bit_index += 1
            previous_state = state
            if state == 5:
                stalled = True
                break
        assert stalled
        assert bit_index == 72
        assert ((status >> 20) & 15) == 8
        assert status & (1 << 27)
        assert await peek(dut, 0x1c) == 1
        for unused in range(12):
            await tick(dut)
        assert ((await peek(dut, 4) >> 8) & 7) == 5
        assert await peek(dut, 0x2c) == 0
        assert await peek(dut, 0x24) == data[0]
        assert await peek(dut, 0x24) == data[0]
        assert await read(dut, 0x24) == data[0]
        await wait_idle(dut)
        await tick(dut)
        assert await peek(dut, 0x1c) == 0
        assert ((await peek(dut, 4) >> 20) & 15) == 8
        for byte in data[1:]:
            assert await read(dut, 0x24) == byte
        assert await peek(dut, 0x24) == 0
        assert ((await peek(dut, 4) >> 20) & 15) == 0


@cocotb.test()
async def stalls_abort_and_start_threshold(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 0)
    await write(dut, 0x0c, 0)
    await write(dut, 0x28, 3 << 16)
    await write(dut, 0x18, 3)
    await write(dut, 0x20, 0x11)
    await write(dut, 0x20, 0x22)
    await write(dut, 0x10, 0x4002)
    for unused in range(20):
        await tick(dut)
    status = await peek(dut, 4)
    assert status & 1
    assert ((status >> 8) & 7) == 0
    assert int(dut.cs_n_o.value) == 1

    # A busy write is rejected, even after disabling the controller.
    await write(dut, 0x00, 0)
    await write(dut, 0x10, 0x55)
    assert await peek(dut, 0x10) == 0x4002
    assert (await peek(dut, 0x2c) & 3) == 3
    await write(dut, 0x20, 0x33)
    await wait_idle(dut)
    await tick(dut)
    assert await peek(dut, 0x44) & 1
    assert await peek(dut, 0x1c) == 0

    # A normal TX stall holds CS active until data arrives.
    await write(dut, 0x00, 0x601)
    await write(dut, 0x28, 0)
    await write(dut, 0x18, 1)
    await write(dut, 0x2c, 0x3f)
    await write(dut, 0x10, 0x4002)
    for unused in range(200):
        await tick(dut)
        status = await peek(dut, 4)
        if ((status >> 8) & 7) == 4:
            break
    else:
        assert False, "no TXWAIT"
    assert int(dut.cs_n_o.value) == 0
    assert await peek(dut, 0x1c) == 1
    assert await peek(dut, 0x2c) == 0
    await write(dut, 0x20, 0xa6)
    await wait_idle(dut)
    assert await peek(dut, 0x1c) == 0

    # NOSTALL turns the same condition into an abort and error.
    await write(dut, 0x44, 0x0d)
    await write(dut, 0x00, 5)
    await write(dut, 0x10, 0x4002)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x2c) & 0x10) != 0
    ris = await peek(dut, 0x44)
    assert ris & 8
    assert not (ris & 1)
    assert await peek(dut, 0x1c) == 1

    # Abort a frame in progress; no DONE should be reported.
    await write(dut, 0x2c, 0x3f)
    await write(dut, 0x44, 0x0d)
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 4)
    await write(dut, 0x18, 0)
    await write(dut, 0x10, 0x9f)
    for unused in range(8):
        await tick(dut)
    assert int(dut.cs_n_o.value) == 0
    await write(dut, 0x00, 0x101)
    await wait_idle(dut)
    await tick(dut)
    ris = await peek(dut, 0x44)
    assert ris & 8
    assert not (ris & 1)


async def poll_case(dut, miso, cfg, polltime, command,
                    expected_count, expected_status, expected_timeout,
                    expected_frames):
    await write(dut, 0x00, 0x601)
    await write(dut, 0x08, 3)
    await write(dut, 0x0c, 0)
    await write(dut, 0x18, 0)
    await write(dut, 0x30, cfg)
    await write(dut, 0x34, polltime)
    await write(dut, 0x3c, 0x50)
    await write(dut, 0x44, 0x0d)
    dut.miso_i.value = miso
    await write(dut, 0x10, command)

    dut.PADDR.value = 4
    frames = []
    previous_cs = 1
    previous_state = 0
    for unused in range(10000):
        await tick(dut)
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        cs = int(dut.cs_n_o.value)
        state = (status >> 8) & 7
        if previous_cs == 1 and cs == 0:
            frames.append([])
        if cs == 0 and state == 2 and previous_state != 2:
            frames[-1].append(int(dut.mosi_o.value))
        previous_cs = cs
        previous_state = state
        if not (status & 1):
            break
    else:
        assert False, "poll operation did not finish"
    await tick(dut)
    pollstat = await peek(dut, 0x38)
    assert (pollstat & 0xff) == expected_status
    assert ((pollstat >> 8) & 0xff) == expected_count
    ris = await peek(dut, 0x44)
    assert bool(ris & 4) == expected_timeout
    assert bool(ris & 1) != expected_timeout
    assert len(frames) == len(expected_frames)
    for frame, opcode in zip(frames, expected_frames):
        assert frame[:8] == bits(opcode, 8)
    assert ((await peek(dut, 4) >> 20) & 15) == 0


@cocotb.test()
async def polling(dut):
    await reset(dut)
    # A clear status bit wins even when this evaluation decrements TOCNT to zero.
    await poll_case(dut, 0, 0x00000235, (1 << 16) | (1 << 8),
                    0x1809a, 1, 0, False, [0x50, 0x9a, 0x35])
    assert (await peek(dut, 4) & 0x80) != 0
    assert (await peek(dut, 0x38) >> 16) == 0

    # Two busy status reads exhaust an evaluation-count timeout.
    await poll_case(dut, 1, 0x00010305, (2 << 16) | (1 << 8),
                    0x800b, 2, 0xff, True, [0x0b, 0x05, 0x05])
    assert (await peek(dut, 0x38) >> 16) == 0

    # A tick-based timeout can expire during the initial interval.
    await poll_case(dut, 1, 0x00050005, 2 << 16,
                    0x8006, 0, 0xff, True, [0x06])
