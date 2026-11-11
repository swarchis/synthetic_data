import cocotb
AUD=[0]
from cocotb.triggers import Timer


EDGE=[0]
async def tick(dut):
    dut.PCLK.value = 0
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    EDGE[0]+=1
    await Timer(5, unit="ns")
    if AUD[0]:
        u=dut.u_eng
        print("AUDIT edge",EDGE[0],"cs",int(dut.cs_n_o.value),"sck",int(dut.sck_o.value),"mosi",int(dut.mosi_o.value),"state",int(u.state.value),"psel",int(dut.PSEL.value),"pw",int(dut.PWRITE.value),"paddr",hex(int(dut.PADDR.value)))
    assert int(dut.PREADY.value) == 1


async def reset(dut):
    dut.PCLK.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    await tick(dut)
    await tick(dut)
    dut.PRESETn.value = 1
    await tick(dut)


async def write(dut, addr, value):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = value
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def read(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


def bits(value, width):
    return [(value >> n) & 1 for n in range(width - 1, -1, -1)]


async def start_command(dut, cmd):
    await write(dut, 0x0C, cmd | 0x80000000)
    assert (await peek(dut, 0x20)) & 1
    assert int(dut.cs_n_o.value) == 1
    await tick(dut)
    assert int(dut.cs_n_o.value) == 0


async def check_frame(dut, opcode, address_bits, dummy, tx_bytes, rx_bytes,
                      div, css, csh, mode, outside_mode, writes=None):
    # Called immediately after the falling edge of chip select.
    if writes is None:
        writes = {}
    t = div + 1
    header = bits(opcode, 8) + address_bits + [0] * dummy
    data_bits = []
    for byte in tx_bytes:
        data_bits += bits(byte, 8)
    cells = header + data_bits
    input_bits = []
    for byte in rx_bytes:
        input_bits += bits(byte, 8)

    assert len(tx_bytes) == len(rx_bytes)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == mode
    assert int(dut.mosi_o.value) == 0

    setup = (css + 1) * t
    hold_start = setup + 2 * len(cells) * t
    end = hold_start + (csh + 1) * t

    for n in range(1, end + 1):
        if setup <= n < hold_start:
            cell = (n - setup) // (2 * t)
            data_index = cell - len(header)
            if 0 <= data_index < len(input_bits):
                dut.miso_i.value = input_bits[data_index]
            else:
                dut.miso_i.value = 0
        if n in writes:
            addr, value = writes[n]
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = 1
            dut.PADDR.value = addr
            dut.PWDATA.value = value
        await tick(dut)
        if n in writes:
            dut.PSEL.value = 0
            dut.PENABLE.value = 0
            dut.PWRITE.value = 0

        if n == end:
            expected_cs = 1
            expected_sck = outside_mode
            expected_mosi = 0
        elif n < setup:
            expected_cs = 0
            expected_sck = mode
            expected_mosi = 0
        elif n < hold_start:
            expected_cs = 0
            cell = (n - setup) // (2 * t)
            phase = (n - setup) % (2 * t)
            expected_sck = 0 if phase < t else 1
            expected_mosi = cells[cell]
        else:
            expected_cs = 0
            expected_sck = mode
            expected_mosi = cells[-1]

        assert int(dut.cs_n_o.value) == expected_cs, ("cs", n)
        assert int(dut.sck_o.value) == expected_sck, ("sck", n)
        assert int(dut.mosi_o.value) == expected_mosi, ("mosi", n)


@cocotb.test()
async def registers_fifos_and_interrupts(dut):
    await reset(dut)
    defaults = {
        0x00: 0, 0x04: 4, 0x08: 0x30101, 0x0C: 0,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0x28, 0x24: 0x01000000, 0x28: 0,
        0x2C: 0, 0x30: 0, 0x34: 0, 0x38: 0x53460102,
        0x3C: 0, 0xFFC: 0,
    }
    for addr in defaults:
        assert await peek(dut, addr) == defaults[addr]

    for addr, mask in [
        (0x00, 7), (0x04, 0xFF), (0x08, 0xF0F0F),
        (0x0C, 0x3F3FF), (0x10, 0xFFFFFFFF),
        (0x14, 0xFFFF), (0x24, 0xFFFFFF0F), (0x2C, 7),
    ]:
        # Avoid GO and CTRL actions while testing stored fields.
        value = 0x7FFFFFFF if addr == 0x0C else 0xFFFFF8FF
        if addr == 0x00:
            value = 7
        await write(dut, addr, value)
        assert await peek(dut, addr) == (value & mask)
        assert await peek(dut, 0xA0001000 + addr + 3) == (value & mask)

    for addr in [0x20, 0x28, 0x38, 0x3C, 0xFFC]:
        old = await peek(dut, addr)
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == old

    # PRDATA is not qualified by the APB controls.
    dut.PADDR.value = 0x203B
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x53460102
    dut.PWRITE.value = 0

    await write(dut, 0x00, 1)
    await write(dut, 0x2C, 2)
    assert await read(dut, 0x1C) == 0
    assert await peek(dut, 0x34) == 2
    assert await peek(dut, 0x30) == 2
    assert int(dut.IRQ.value) == 0
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 2)
    assert await peek(dut, 0x34) == 2
    await write(dut, 0x34, 2)
    assert await peek(dut, 0x30) == 0
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0

    for i in range(8):
        await write(dut, 0x18, 0x100 + i)
        status = await peek(dut, 0x20)
        assert ((status >> 8) & 15) == i + 1
        assert ((status >> 2) & 1) == (i == 7)
        assert (status & 8) == 0
    await write(dut, 0x18, 0xEE)
    assert await peek(dut, 0x34) == 1
    assert ((await peek(dut, 0x20)) >> 8) & 15 == 8
    assert await peek(dut, 0x18) == 0
    await write(dut, 0x00, 0x101)
    assert (await peek(dut, 0x20)) == 0x28
    assert await peek(dut, 0x00) == 1
    await write(dut, 0x34, 1)
    assert await peek(dut, 0x34) == 0

    # Disabled and invalid starts store CMD but set BADCMD.
    await write(dut, 0x00, 0)
    await write(dut, 0x0C, 0x8000009F)
    assert await peek(dut, 0x0C) == 0x9F
    assert await peek(dut, 0x34) == 8
    assert ((await peek(dut, 0x20)) & 1) == 0
    await write(dut, 0x34, 8)
    await write(dut, 0x00, 1)
    await write(dut, 0x0C, 0x80000355)
    assert await peek(dut, 0x34) == 8
    assert ((await peek(dut, 0x20)) & 1) == 0


@cocotb.test()
async def serial_frames_and_capture(dut):
    cases = [
        # opcode, amode, address, dummy, direction, data, div, css, csh, mode, late
        (0x9F, 0, 0, 0, 0, [], 0, 0, 0, 0, 0),
        (0xA5, 1, 0xC3916B27, 3, 1, [0x81, 0x3C, 0xE7], 2, 1, 2, 0, 0),
        (0x6B, 2, 0x9234A5E1, 7, 0, [0x96, 0x3D, 0xA1], 3, 2, 1, 1, 0),
        (0x35, 0, 0, 15, 0, [0x53, 0xC6], 3, 0, 0, 0, 1),
        (0x02, 2, 0xFEDCBA98, 0, 1, [0x00, 0xFF, 0xA5, 0x5A], 2, 0, 3, 1, 1),
    ]
    for opcode, amode, address, dummy, direction, data, div, css, csh, mode, late in cases:
        await reset(dut)
        await write(dut, 0x00, 1 | (mode << 1) | (late << 2))
        await write(dut, 0x04, div)
        await write(dut, 0x08, css | (csh << 8))
        await write(dut, 0x10, address)
        await write(dut, 0x14, len(data))
        if direction:
            for byte in data:
                await write(dut, 0x18, byte)
        cmd = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
        await start_command(dut, cmd)
        addr_bits = []
        if amode == 1:
            addr_bits = bits(address & 0xFFFFFF, 24)
        elif amode == 2:
            addr_bits = bits(address, 32)
        tx = data if direction else [0] * len(data)
        rx = [0] * len(data) if direction else data
        # Change command registers and frame configuration after capture.
        new_mode = 1 - mode
        changes = {
            1: (0x04, 0xFF),
            2: (0x08, 0xF0F0F),
            3: (0x00, 1 | (new_mode << 1) | ((1 - late) << 2)),
            4: (0x10, 0x12345678),
            5: (0x14, 0xFFFF),
            6: (0x0C, 0x00020011),
        }
        await check_frame(dut, opcode, addr_bits, dummy, tx, rx,
                          div, css, csh, mode, new_mode, changes)
        status = await peek(dut, 0x20)
        assert (status & 1) == 0
        assert (status >> 16) == len(data)
        assert await peek(dut, 0x30) == 1
        assert await peek(dut, 0x34) == 0
        if direction:
            assert ((status >> 8) & 15) == 0
        else:
            assert ((status >> 12) & 15) == len(data)
            for byte in data:
                assert await peek(dut, 0x1C) == byte
                assert await read(dut, 0x1C) == byte
            assert await peek(dut, 0x1C) == 0
        await write(dut, 0x30, 1)
        assert await peek(dut, 0x30) == 0


@cocotb.test()
async def fifo_backpressure_and_busy_error(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 0)
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 1)
    AUD[0]=1
    await start_command(dut, 0x100A6)
    # Setup plus eight opcode cells, reaching the first data decision.
    for unused in range(17):
        await tick(dut)
    status = await peek(dut, 0x20)
    assert (status & 3) == 3
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0

    # A write at a decision tick cannot bypass the empty FIFO.
    await write(dut, 0x18, 0xB2)
    status = await peek(dut, 0x20)
    assert (status & 2) != 0
    assert ((status >> 8) & 15) == 1
    await tick(dut)
    assert ((await peek(dut, 0x20)) & 2) == 0
    assert int(dut.mosi_o.value) == 1
    for bit in bits(0xB2, 8)[1:]:
        await tick(dut)
        assert int(dut.sck_o.value) == 1
        await tick(dut)
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == bit

    # GO while busy is rejected, even with an invalid AMODE.
    await write(dut, 0x0C, 0x80000377)
    assert await peek(dut, 0x34) == 4
    # Last data cell ends, followed by one hold half-period.
    await tick(dut)
    AUD[0]=0
    assert int(dut.cs_n_o.value) == 1
    assert (await peek(dut, 0x20)) >> 16 == 1
    assert await peek(dut, 0x30) == 3

    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 0)
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 10)
    dut.miso_i.value = 1
    await start_command(dut, 0x03)
    for unused in range(300):
        status = await peek(dut, 0x20)
        if status & 2:
            break
        await tick(dut)
    else:
        assert False, "RX FIFO did not stall"
    assert ((status >> 12) & 15) == 8
    assert (status >> 16) == 8
    assert int(dut.cs_n_o.value) == 0
    assert await read(dut, 0x1C) == 0xFF
    assert ((await peek(dut, 0x20)) & 2) == 0
    for unused in range(16):
        await tick(dut)
    status = await peek(dut, 0x20)
    assert (status & 2) != 0
    assert (status >> 16) == 9
    assert await read(dut, 0x1C) == 0xFF
    for unused in range(17):
        await tick(dut)
    status = await peek(dut, 0x20)
    assert (status & 1) == 0
    assert (status >> 16) == 10
    assert ((status >> 12) & 15) == 8
    for unused in range(8):
        assert await read(dut, 0x1C) == 0xFF
    assert await peek(dut, 0x20) & 0x20


@cocotb.test()
async def polling_match_timeout_and_interval(dut):
    for match in [False, True]:
        await reset(dut)
        await write(dut, 0x00, 1)
        await write(dut, 0x04, 2)
        # CSD = 1 gives 6 cycles; interval is longer.
        await write(dut, 0x08, 0x10000)
        await write(dut, 0x14, 0x1234)
        await write(dut, 0x24, (11 << 16) | (3 << 8) | 0x0B)
        await write(dut, 0x2C, 5)
        await start_command(dut, 0x20005)
        values = [0x12, 0x02, 0x08 if match else 0x22]
        for index, value in enumerate(values):
            await check_frame(dut, 0x05, [], 0, [0], [value],
                              2, 0, 0, 0, 0)
            assert await peek(dut, 0x28) == ((index + 1) << 8) | value
            status = await peek(dut, 0x20)
            assert (status >> 16) == index + 1
            assert ((status >> 12) & 15) == 0
            if index < 2:
                assert status & 1
                for unused in range(10):
                    await tick(dut)
                    assert int(dut.cs_n_o.value) == 1
                await tick(dut)
                assert int(dut.cs_n_o.value) == 0
            else:
                assert (status & 1) == 0
        assert await peek(dut, 0x30) == (1 if match else 4)
        await tick(dut)
        assert int(dut.IRQ.value) == 1
        await write(dut, 0x30, 5)
        assert await peek(dut, 0x30) == 0
        await tick(dut)
        assert int(dut.IRQ.value) == 0


@cocotb.test()
async def abort_and_deselect(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 2)
    # CSH=2, CSD=3.
    await write(dut, 0x08, 0x30200)
    await write(dut, 0x14, 1)
    await write(dut, 0x18, 0xA5)
    await start_command(dut, 0x10002)
    for unused in range(7):
        await tick(dut)
    held_mosi = int(dut.mosi_o.value)
    await write(dut, 0x00, 0x401)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == held_mosi
    assert ((await peek(dut, 0x20)) >> 8) & 15 == 0
    for unused in range(8):
        await tick(dut)
        assert int(dut.cs_n_o.value) == 0
    await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.mosi_o.value) == 0
    assert await peek(dut, 0x34) == 0x10
    assert await peek(dut, 0x30) == 2

    # A new start waits for the previous frame's captured deselect time.
    await write(dut, 0x0C, 0x8000009F)
    assert (await peek(dut, 0x20)) & 1
    for unused in range(10):
        await tick(dut)
        assert int(dut.cs_n_o.value) == 1
    await tick(dut)
    assert int(dut.cs_n_o.value) == 0

    # Abort this frame, then abort a command waiting in the deselect interval.
    await write(dut, 0x00, 0x401)
    for unused in range(9):
        await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x34, 0x10)
    await write(dut, 0x0C, 0x80000055)
    assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x00, 0x401)
    assert int(dut.cs_n_o.value) == 1
    assert ((await peek(dut, 0x20)) & 1) == 0
    assert await peek(dut, 0x34) == 0x10
    assert (await peek(dut, 0x30)) == 2
