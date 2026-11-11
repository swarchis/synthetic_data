import cocotb
from cocotb.triggers import Timer


async def step(dut):
    dut.PCLK.value = 0
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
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
    await step(dut)
    await step(dut)
    dut.PRESETn.value = 1
    await step(dut)


async def wr(dut, addr, data):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def rd(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def wait_status(dut, mask, value, limit=3000):
    dut.PADDR.value = 0x20
    for i in range(limit):
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        if status & mask == value:
            return status
        await step(dut)
    assert False, "status wait timed out"


def status_value(busy, stall, tx, rx, count):
    return (
        busy
        | (stall << 1)
        | ((tx == 8) << 2)
        | ((tx == 0) << 3)
        | ((rx == 8) << 4)
        | ((rx == 0) << 5)
        | (tx << 8)
        | (rx << 12)
        | (count << 16)
    )


@cocotb.test()
async def registers_errors_and_irq(dut):
    await reset(dut)
    defaults = [
        (0x00, 0),
        (0x04, 4),
        (0x08, 0x00030101),
        (0x0C, 0),
        (0x10, 0),
        (0x14, 0),
        (0x18, 0),
        (0x1C, 0),
        (0x20, 0x28),
        (0x24, 0x01000000),
        (0x28, 0),
        (0x2C, 0),
        (0x30, 0),
        (0x34, 0),
        (0x38, 0x53460102),
    ]
    for addr, value in defaults:
        assert await peek(dut, addr) == value
        assert await peek(dut, 0xABCD1000 + addr + 3) == value

    for addr in [0x3C, 0x40, 0x100, 0xFFC]:
        assert await peek(dut, addr) == 0
        await wr(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0

    fields = [
        (0x00, 0xF8, 0x00),
        (0x04, 0xABCDEFA5, 0xA5),
        (0x08, 0xFFFFFFFF, 0x000F0F0F),
        (0x0C, 0x7FFFFFFF, 0x0003F3FF),
        (0x10, 0x89ABCDEF, 0x89ABCDEF),
        (0x14, 0xABCDEF12, 0xEF12),
        (0x24, 0xFFFFFFFF, 0xFFFFFF0F),
        (0x2C, 0xFFFFFFF8, 0),
    ]
    for addr, data, expected in fields:
        await wr(dut, 0x9000 + addr + 1, data)
        assert await peek(dut, addr) == expected

    for addr in [0x1C, 0x20, 0x28, 0x38]:
        old = await peek(dut, addr)
        await wr(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == old

    # Reads are combinational even when the APB controls indicate a write.
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    assert await peek(dut, 0x38) == 0x53460102
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    assert await peek(dut, 0x10) == 0x89ABCDEF
    dut.PSEL.value = 0
    dut.PWRITE.value = 0

    await wr(dut, 0x2C, 2)
    # Empty RX read sets RXUNF; IRQ follows the error one edge later.
    assert await rd(dut, 0x1C) == 0
    assert await peek(dut, 0x34) == 2
    assert await peek(dut, 0x30) == 2
    assert int(dut.IRQ.value) == 0
    await step(dut)
    assert int(dut.IRQ.value) == 1
    await wr(dut, 0x30, 2)
    assert await peek(dut, 0x34) == 2
    await wr(dut, 0x34, 0)
    assert await peek(dut, 0x34) == 2
    await wr(dut, 0x34, 2)
    assert await peek(dut, 0x30) == 0
    assert int(dut.IRQ.value) == 1
    await step(dut)
    assert int(dut.IRQ.value) == 0

    # Disabled start, and invalid address mode even when enabled.
    await wr(dut, 0x0C, 0x8000009F)
    assert await peek(dut, 0x34) == 8
    assert await peek(dut, 0x0C) == 0x9F
    assert (await peek(dut, 0x20)) & 1 == 0
    await wr(dut, 0x34, 8)
    await wr(dut, 0x00, 1)
    await wr(dut, 0x0C, 0x800003A5)
    assert await peek(dut, 0x34) == 8
    assert await peek(dut, 0x0C) == 0x3A5
    await wr(dut, 0x34, 8)

    # FIFO full, overflow, ignored extra write, and flush.
    for i in range(8):
        await wr(dut, 0x18, 0x100 + i)
        assert await peek(dut, 0x20) == status_value(0, 0, i + 1, 0, 0)
    await wr(dut, 0x18, 0x55)
    assert await peek(dut, 0x34) == 1
    assert await peek(dut, 0x20) == status_value(0, 0, 8, 0, 0)
    await wr(dut, 0x00, 0x101)
    assert await peek(dut, 0x00) == 1
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, 0)
    await wr(dut, 0x34, 0x1F)
    assert await peek(dut, 0x34) == 0


async def check_frame(dut, mode, late, div, css, csh, amode, dummy,
                      opcode, address, direction, data):
    await reset(dut)
    await wr(dut, 0x00, 1 | (mode << 1) | (late << 2))
    await wr(dut, 0x04, div)
    await wr(dut, 0x08, css | (csh << 8) | (2 << 16))
    await wr(dut, 0x10, address)
    await wr(dut, 0x14, len(data))
    if direction:
        for byte in data:
            await wr(dut, 0x18, byte)

    cmd = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await wr(dut, 0x0C, 0x80000000 | cmd)
    assert await peek(dut, 0x0C) == cmd
    assert int(dut.cs_n_o.value) == 1
    assert (await peek(dut, 0x20)) & 1 == 1

    await step(dut)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == mode
    assert int(dut.mosi_o.value) == 0

    prefix = [(opcode >> i) & 1 for i in range(7, -1, -1)]
    if amode == 1:
        prefix += [(address >> i) & 1 for i in range(23, -1, -1)]
    elif amode == 2:
        prefix += [(address >> i) & 1 for i in range(31, -1, -1)]
    prefix += [0] * dummy
    bits = list(prefix)
    for byte in data:
        if direction:
            bits += [(byte >> i) & 1 for i in range(7, -1, -1)]
        else:
            bits += [0] * 8

    t = div + 1
    setup = css + 1
    nbits = len(bits)
    total = (css + 2 * nbits + csh + 2) * t

    # Drive each MISO bit so it is present at the input two edges before
    # its specified sampling edge.
    changes = {}
    if not direction:
        for j, byte in enumerate(data):
            for b in range(8):
                cell = len(prefix) + 8 * j + b
                cell_start = (setup + 2 * cell) * t
                sample = cell_start + (2 * t if late else t)
                changes[sample - 2] = (byte >> (7 - b)) & 1

    dut.PADDR.value = 0x20
    for n in range(1, total + 1):
        if n in changes:
            dut.miso_i.value = changes[n]
        await step(dut)
        q = n // t
        if n == total:
            assert int(dut.cs_n_o.value) == 1
            assert int(dut.sck_o.value) == mode
            assert int(dut.mosi_o.value) == 0
        else:
            assert int(dut.cs_n_o.value) == 0
            if q < setup:
                expected_sck = mode
                expected_mosi = 0
            elif q < setup + 2 * nbits:
                cell = (q - setup) // 2
                expected_sck = (q - setup) & 1
                expected_mosi = bits[cell]
            else:
                expected_sck = mode
                expected_mosi = bits[-1]
            assert int(dut.sck_o.value) == expected_sck, (n, q)
            assert int(dut.mosi_o.value) == expected_mosi, (n, q)

        started = 0
        completed = 0
        for j in range(len(data)):
            start_at = (setup + 2 * len(prefix) + 16 * j) * t
            end_at = start_at + 16 * t
            if n >= start_at:
                started += 1
            if n >= end_at:
                completed += 1
        tx = len(data) - started if direction else 0
        rx = completed if not direction else 0
        expected_status = status_value(int(n < total), 0, tx, rx, completed)
        assert int(dut.PRDATA.value) == expected_status, (n, expected_status)

    assert await peek(dut, 0x30) == 1
    assert await peek(dut, 0x34) == 0
    if not direction:
        for byte in data:
            assert await peek(dut, 0x1C) == byte
            assert await rd(dut, 0x1C) == byte
        assert await peek(dut, 0x1C) == 0


@cocotb.test()
async def frame_waveforms_and_data(dut):
    cases = [
        (0, 0, 0, 0, 0, 0, 0, 0x9F, 0, 1, []),
        (1, 1, 1, 2, 3, 1, 5, 0xA6, 0x89ABCDEF, 1,
         [0x00, 0x81, 0x5A, 0xFF]),
        (0, 0, 2, 1, 0, 2, 3, 0x13, 0xA1B2C3D4, 0,
         [0xA5, 0x3C, 0x80, 0x01]),
        (1, 1, 3, 0, 2, 0, 15, 0x6B, 0, 0,
         [0x12, 0xE7, 0x55]),
        (0, 1, 2, 3, 1, 1, 0, 0x02, 0xFF123456, 1,
         [0x96, 0x69, 0xC3, 0x3C, 0x7E, 0x42, 0x11, 0x80]),
    ]
    for case in cases:
        await check_frame(dut, *case)


@cocotb.test()
async def stalls_fifo_order_and_abort(dut):
    await reset(dut)
    await wr(dut, 0x00, 1)
    await wr(dut, 0x04, 1)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x14, 2)
    await wr(dut, 0x0C, 0x80010002)
    status = await wait_status(dut, 3, 3)
    assert status == status_value(1, 1, 0, 0, 0)
    assert int(dut.cs_n_o.value) == 0
    held_mosi = int(dut.mosi_o.value)
    for i in range(13):
        await step(dut)
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == held_mosi
        assert int(dut.PRDATA.value) == status

    # A rejected start still updates CMD, but must not disturb the frame.
    await wr(dut, 0x0C, 0x800003FF)
    assert await peek(dut, 0x34) == 4
    assert await peek(dut, 0x0C) == 0x3FF
    await wr(dut, 0x18, 0xA5)
    await wait_status(dut, 3, 1)
    await wait_status(dut, 3, 3)
    assert (await peek(dut, 0x20)) >> 16 == 1
    await wr(dut, 0x18, 0x5A)
    await wait_status(dut, 1, 0)
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, 2)
    assert await peek(dut, 0x30) == 3
    await wr(dut, 0x34, 4)
    await wr(dut, 0x30, 1)

    # Nine receive bytes: the ninth cannot start until one is removed.
    dut.miso_i.value = 1
    await wr(dut, 0x14, 9)
    await wr(dut, 0x0C, 0x80000003)
    status = await wait_status(dut, 3, 3)
    assert status == status_value(1, 1, 0, 8, 8)
    for i in range(7):
        await step(dut)
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
    assert await rd(dut, 0x1C) == 0xFF
    await wait_status(dut, 1, 0)
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 8, 9)
    for i in range(8):
        assert await rd(dut, 0x1C) == 0xFF
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, 9)

    # Abort from a TX-empty pause, with nontrivial hold timing.
    await wr(dut, 0x30, 5)
    await wr(dut, 0x04, 2)
    await wr(dut, 0x08, 0x0200)
    await wr(dut, 0x14, 1)
    await wr(dut, 0x0C, 0x80010055)
    await wait_status(dut, 3, 3)
    await wr(dut, 0x00, 0x401)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    for i in range(1, 10):
        await step(dut)
        assert int(dut.cs_n_o.value) == (1 if i == 9 else 0)
    assert await peek(dut, 0x34) == 0x10
    assert await peek(dut, 0x30) == 2
    assert (await peek(dut, 0x20)) & 1 == 0


@cocotb.test()
async def polling_and_deselect_timing(dut):
    for match, mode, interval in [(False, 0, 20), (True, 1, 1)]:
        await reset(dut)
        dut.miso_i.value = 1
        await wr(dut, 0x00, 1 | (mode << 1))
        await wr(dut, 0x04, 1)
        await wr(dut, 0x08, 0x00020101)
        # Bit 3 of FF is 1. For timeout, look for 0; for match, look for 1.
        cfg = (interval << 16) | (3 << 8) | (8 if match else 0) | 3
        await wr(dut, 0x24, cfg)
        await wr(dut, 0x14, 0x4321)
        await wr(dut, 0x2C, 5)
        await wr(dut, 0x0C, 0x80020005)
        assert int(dut.cs_n_o.value) == 1
        falls = []
        rises = []
        previous = 1
        for cycle in range(2000):
            await step(dut)
            cs = int(dut.cs_n_o.value)
            if previous == 1 and cs == 0:
                falls.append(cycle)
            if previous == 0 and cs == 1:
                rises.append(cycle)
            previous = cs
            if len(rises) == (1 if match else 3):
                break
        else:
            assert False, "poll did not finish"

        assert falls[0] == 0
        assert len(falls) == len(rises)
        # Setup 2 half-periods, 16 cells, hold 2 half-periods.
        for f, r in zip(falls, rises):
            assert r - f == 36 * 2
        for i in range(1, len(falls)):
            assert falls[i] - rises[i - 1] == max(6, interval)
        count = 1 if match else 3
        assert await peek(dut, 0x28) == (count << 8) | 0xFF
        assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, count)
        assert await peek(dut, 0x30) == (1 if match else 4)
        assert int(dut.IRQ.value) == 0
        await step(dut)
        assert int(dut.IRQ.value) == 1
        await wr(dut, 0x30, 5)
        assert await peek(dut, 0x30) == 0
        assert int(dut.IRQ.value) == 1
        await step(dut)
        assert int(dut.IRQ.value) == 0


@cocotb.test()
async def snapshots_and_waiting_abort(dut):
    await reset(dut)
    await wr(dut, 0x00, 1)
    await wr(dut, 0x04, 3)
    await wr(dut, 0x08, 0x000F0000)
    await wr(dut, 0x14, 0)
    await wr(dut, 0x0C, 0x800000A5)
    await step(dut)
    assert int(dut.cs_n_o.value) == 0

    # Change registers after frame capture. Neither the active command nor
    # the active frame may use these new values.
    await wr(dut, 0x04, 0)
    await wr(dut, 0x08, 0)
    await wr(dut, 0x14, 4)
    await wr(dut, 0x10, 0x12345678)
    await wr(dut, 0x0C, 0x00010133)
    await wr(dut, 0x00, 0)
    # Original frame: setup 1, eight cells, hold 1, all at T=4.
    for i in range(6, 71):  # AUDIT FIX: six writes after F, so the loop covers F+7..F+71
        await step(dut)
        if int(dut.cs_n_o.value) != 0:
            print("AUDIT cs rose at loop i =", i, "= edge F +", i + 1)
        assert int(dut.cs_n_o.value) == 0
    await step(dut)
    assert int(dut.cs_n_o.value) == 1
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, 0)
    assert await peek(dut, 0x30) == 1

    # The old frame's CSD and divider enforce 64 cycles deselect, even
    # though the corresponding registers have since changed.
    await wr(dut, 0x00, 1)
    await wr(dut, 0x0C, 0x80000006)
    assert int(dut.cs_n_o.value) == 1
    assert (await peek(dut, 0x20)) & 1 == 1
    # Abort while waiting; no frame may begin.
    await wr(dut, 0x00, 0x401)
    assert int(dut.cs_n_o.value) == 1
    assert (await peek(dut, 0x20)) & 1 == 0
    assert await peek(dut, 0x34) == 0x10
    for i in range(70):
        await step(dut)
        assert int(dut.cs_n_o.value) == 1

    # Reset is asynchronous, including while a command is running.
    await wr(dut, 0x34, 0x1F)
    await wr(dut, 0x0C, 0x8000009F)
    await step(dut)
    assert int(dut.cs_n_o.value) == 0
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x20) == 0x28
    assert await peek(dut, 0x04) == 4
    await step(dut)
    dut.PRESETn.value = 1
    await step(dut)
