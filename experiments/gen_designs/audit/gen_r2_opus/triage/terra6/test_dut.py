import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def tick(self):
        self.dut.PCLK.value = 0
        await Timer(5, unit="ns")
        self.dut.PCLK.value = 1
        await Timer(5, unit="ns")
        assert int(self.dut.PREADY.value) == 1

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        await Timer(1, unit="ns")
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.tick()
        await self.tick()
        d.PRESETn.value = 1

    async def write(self, addr, data):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return value

    async def wait_status(self, mask, value, limit=3000):
        for unused in range(limit):
            if (await self.peek(0x20)) & mask == value:
                return
            await self.tick()
        assert False, "status wait timed out"


def bits(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_and_errors(dut):
    b = Bench(dut)
    await b.reset()

    defaults = [
        (0x00, 0), (0x04, 4), (0x08, 0x30101), (0x0c, 0),
        (0x10, 0), (0x14, 0), (0x18, 0), (0x1c, 0),
        (0x20, 0x28), (0x24, 0x01000000), (0x28, 0),
        (0x2c, 0), (0x30, 0), (0x34, 0), (0x38, 0x53460102),
        (0x3c, 0), (0xffc, 0),
    ]
    for addr, expected in defaults:
        assert await b.peek(addr) == expected
        assert await b.peek(0xabc01000 + addr + 3) == expected

    # Writes require all three APB controls. PRDATA is independent of them.
    dut.PADDR.value = 4
    dut.PWDATA.value = 0x77
    for sel, enable, write in [(0, 1, 1), (1, 0, 1), (1, 1, 0)]:
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = write
        await b.tick()
        assert await b.peek(4) == 4
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0

    for addr, data, expected in [
        (0x04, 0xffffffff, 0xff),
        (0x08, 0xffffffff, 0x000f0f0f),
        (0x0c, 0x7fffffff, 0x0003f3ff),
        (0x10, 0x87654321, 0x87654321),
        (0x14, 0xabcdef12, 0xef12),
        (0x24, 0xffffffff, 0xffffff0f),
        (0x2c, 0xffffffff, 7),
    ]:
        await b.write(0x1000 + addr + 2, data)
        assert await b.peek(addr) == expected

    for addr in [0x1c, 0x20, 0x28, 0x38, 0x3c, 0xffc]:
        before = await b.peek(addr)
        await b.write(addr, 0xffffffff)
        assert await b.peek(addr) == before

    await b.write(0x00, 0x307)
    assert await b.peek(0x00) == 7
    await b.write(0x00, 0)
    await b.write(0x2c, 2)

    # Rejected commands still update CMD; BADCMD raises IRQ one edge later.
    await b.write(0x0c, 0x800112a5)
    assert await b.peek(0x0c) == 0x112a5
    assert await b.peek(0x34) == 8
    assert await b.peek(0x30) == 2
    assert int(dut.IRQ.value) == 0
    await b.tick()
    assert int(dut.IRQ.value) == 1
    await b.write(0x30, 2)
    assert await b.peek(0x34) == 8
    await b.write(0x34, 0)
    assert await b.peek(0x34) == 8
    await b.write(0x34, 8)
    assert await b.peek(0x30) == 0
    assert int(dut.IRQ.value) == 1
    await b.tick()
    assert int(dut.IRQ.value) == 0

    await b.write(0x00, 1)
    await b.write(0x0c, 0x8000039f)
    assert await b.peek(0x34) == 8
    assert (await b.peek(0x20)) & 1 == 0
    await b.write(0x34, 0x1f)

    # FIFO fill, overflow, flush and empty read.
    for i in range(8):
        await b.write(0x18, 0x100 + i)
        status = await b.peek(0x20)
        assert (status >> 8) & 15 == i + 1
        assert bool(status & 4) == (i == 7)
    await b.write(0x18, 0x55)
    assert await b.peek(0x34) == 1
    assert (await b.peek(0x20) >> 8) & 15 == 8
    assert await b.peek(0x18) == 0
    await b.write(0x00, 0x101)
    assert (await b.peek(0x20)) & 0xf0c == 8
    assert await b.read(0x1c) == 0
    assert await b.peek(0x34) == 3
    # Merely displaying RXDATA is not a read transfer.
    await b.write(0x34, 3)
    assert await b.peek(0x1c) == 0
    await b.tick()
    assert await b.peek(0x34) == 0


async def check_frame(b, mode, late, div, css, csh, amode, dummy, direction, data):
    d = b.dut
    await b.reset()
    addr = 0xa5693ce7
    opcode = 0xb2
    tx = data if direction else []
    rx = data if not direction else []
    await b.write(0x00, 1 | (mode << 1) | (late << 2))
    await b.write(0x04, div)
    await b.write(0x08, css | (csh << 8) | (2 << 16))
    await b.write(0x10, addr)
    await b.write(0x14, len(data))
    for byte in tx:
        await b.write(0x18, byte)

    command = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await b.write(0x0c, 0x80000000 | command)
    assert (await b.peek(0x20)) & 1 == 1
    assert int(d.cs_n_o.value) == 1
    await b.tick()
    assert int(d.cs_n_o.value) == 0
    assert int(d.sck_o.value) == mode
    assert int(d.mosi_o.value) == 0

    serial = bits(opcode, 8)
    if amode == 1:
        serial += bits(addr & 0xffffff, 24)
    elif amode == 2:
        serial += bits(addr, 32)
    serial += [0] * dummy
    prefix = len(serial)
    if direction:
        for byte in data:
            serial += bits(byte, 8)
    else:
        serial += [0] * (8 * len(data))

    input_bits = []
    for byte in rx:
        input_bits += bits(byte, 8)

    half = div + 1
    setup = css + 1
    total_ticks = setup + 2 * len(serial) + csh + 1
    expected_sck = mode
    expected_mosi = 0
    txlevel = len(tx)
    rxlevel = 0
    count = 0

    for elapsed in range(1, total_ticks * half + 1):
        q = elapsed // half
        if elapsed % half == 0 and setup <= q < setup + 2 * len(serial):
            offset = q - setup
            if offset % 2 == 0:
                k = offset // 2
                if not direction and k >= prefix:
                    d.miso_i.value = input_bits[k - prefix]
        await b.tick()

        if elapsed % half == 0:
            if q == total_ticks:
                expected_sck = mode
                expected_mosi = 0
            elif setup <= q < setup + 2 * len(serial):
                offset = q - setup
                if offset % 2 == 0:
                    k = offset // 2
                    expected_sck = 0
                    expected_mosi = serial[k]
                    if direction and k >= prefix and (k - prefix) % 8 == 0:
                        txlevel -= 1
                else:
                    expected_sck = 1
            elif q == setup + 2 * len(serial):
                expected_sck = mode

            for j in range(len(data)):
                if q == setup + 2 * (prefix + 8 * (j + 1)):
                    count += 1
                    if not direction:
                        rxlevel += 1

        assert int(d.cs_n_o.value) == (1 if q == total_ticks and elapsed % half == 0 else 0), (
            f"CS elapsed={elapsed}"
        )
        assert int(d.sck_o.value) == expected_sck, f"SCK elapsed={elapsed}"
        assert int(d.mosi_o.value) == expected_mosi, f"MOSI elapsed={elapsed}"
        status = await b.peek(0x20)
        assert (status >> 16) == count, f"DCOUNT elapsed={elapsed}"
        assert (status >> 8) & 15 == txlevel, f"TX level elapsed={elapsed}"
        assert (status >> 12) & 15 == rxlevel, f"RX level elapsed={elapsed}"
        assert (status & 2) == 0
        assert bool(status & 1) == (elapsed != total_ticks * half)

    assert await b.peek(0x30) == 1
    assert await b.peek(0x34) == 0
    if not direction:
        for byte in data:
            assert await b.peek(0x1c) == byte
            assert await b.peek(0x1c) == byte
            assert await b.read(0x1c) == byte
        assert await b.peek(0x1c) == 0
        assert (await b.peek(0x20) & 0x20) != 0


@cocotb.test()
async def serial_frames(dut):
    b = Bench(dut)
    cases = [
        (0, 0, 0, 0, 0, 0, 0, 1, []),
        (1, 0, 1, 2, 1, 1, 3, 1, [0x81, 0x36, 0xed]),
        (0, 1, 2, 1, 3, 2, 15, 1, [0x00, 0xff, 0xa5]),
        (0, 0, 3, 0, 0, 0, 0, 0, [0xa6, 0x39]),
        (1, 1, 2, 2, 2, 1, 5, 0, [0x53, 0xc9, 0x80]),
        (1, 0, 3, 1, 0, 2, 1, 0, [0x01, 0xfe]),
    ]
    for case in cases:
        await check_frame(b, *case)


@cocotb.test()
async def stalls_and_abort(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    await b.write(0x08, 0x00000200)
    await b.write(0x14, 2)
    await b.write(0x0c, 0x8001009a)
    await b.wait_status(3, 3)
    assert int(dut.cs_n_o.value) == 0
    held_mosi = int(dut.mosi_o.value)
    for unused in range(12):
        await b.tick()
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == held_mosi
        assert (await b.peek(0x20) & 3) == 3
    await b.write(0x18, 0xa5)
    await b.wait_status(2, 0)
    await b.wait_status(3, 3)
    assert (await b.peek(0x20) >> 16) == 1

    # An abort in a pause restarts the hold timing from its write edge.
    await b.write(0x00, 0x401)
    assert (await b.peek(0x20) & 3) == 1
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    for unused in range(5):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
    await b.tick()
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x20) & 1) == 0
    assert await b.peek(0x34) == 0x10
    assert await b.peek(0x30) == 2

    # RX backpressure after the eighth byte; freeing slots resumes the frame.
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x00, 1)
    await b.write(0x04, 2)
    await b.write(0x08, 0)
    await b.write(0x14, 10)
    await b.write(0x0c, 0x80000003)
    await b.wait_status(3, 3, 5000)
    status = await b.peek(0x20)
    assert status >> 16 == 8
    assert (status >> 12) & 15 == 8
    assert status & 0x10
    for unused in range(10):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
        assert (await b.peek(0x20) >> 16) == 8
    assert await b.read(0x1c) == 0xff
    assert await b.read(0x1c) == 0xff
    await b.wait_status(1, 0, 3000)
    status = await b.peek(0x20)
    assert status >> 16 == 10
    assert (status >> 12) & 15 == 8
    for unused in range(8):
        assert await b.read(0x1c) == 0xff
    assert await b.peek(0x34) == 0
    assert await b.peek(0x30) == 1


@cocotb.test()
async def polling_and_interrupts(dut):
    b = Bench(dut)
    for miso, polarity, maxpoll, expected_count, expected_int in [
        (0, 1, 3, 3, 4),
        (1, 1, 1, 1, 1),
        (0, 0, 2, 1, 1),
    ]:
        await b.reset()
        dut.miso_i.value = miso
        await b.write(0x00, 1)
        await b.write(0x04, 1)
        await b.write(0x08, 0x00020000)
        await b.write(0x14, 7)
        await b.write(0x24, (11 << 16) | (maxpoll << 8) | (polarity << 3) | 5)
        await b.write(0x2c, 7)
        await b.write(0x0c, 0x80030005)
        last_cs = 1
        falls = []
        rises = []
        for edge in range(1, 1000):
            await b.tick()
            cs = int(dut.cs_n_o.value)
            if last_cs == 1 and cs == 0:
                falls.append(edge)
            if last_cs == 0 and cs == 1:
                rises.append(edge)
            last_cs = cs
            if len(rises) == expected_count:
                break
        assert len(falls) == expected_count
        assert len(rises) == expected_count
        assert falls[0] == 1
        for i in range(expected_count):
            assert rises[i] - falls[i] == 68
            if i:
                assert falls[i] - rises[i - 1] == 11
        assert (await b.peek(0x20) >> 16) == expected_count
        assert (await b.peek(0x20) & 1) == 0
        assert await b.peek(0x28) == (expected_count << 8) | (0xff if miso else 0)
        assert await b.peek(0x30) == expected_int
        assert (await b.peek(0x20) & 0xff00) == 0
        assert int(dut.IRQ.value) == 0
        await b.tick()
        assert int(dut.IRQ.value) == 1
        await b.write(0x30, expected_int)
        assert await b.peek(0x30) == 0
        assert int(dut.IRQ.value) == 1
        await b.tick()
        assert int(dut.IRQ.value) == 0


@cocotb.test()
async def busy_capture_and_waiting_abort(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 2)
    await b.write(0x08, 0x000f0000)
    await b.write(0x14, 0)
    await b.write(0x0c, 0x800000a5)
    await b.tick()
    assert int(dut.cs_n_o.value) == 0
    # New command fields are stored, but cannot replace the running command.
    await b.write(0x0c, 0x8000035a)
    assert await b.peek(0x0c) == 0x35a
    assert await b.peek(0x34) == 4
    await b.write(0x00, 0)
    await b.wait_status(1, 0)
    assert await b.peek(0x30) == 3
    await b.write(0x34, 4)
    await b.write(0x30, 1)

    # A new command waits for the previous frame's captured deselect time.
    await b.write(0x00, 1)
    await b.write(0x0c, 0x8000009f)
    assert (await b.peek(0x20) & 1) == 1
    assert int(dut.cs_n_o.value) == 1
    await b.write(0x00, 0x401)
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x20) & 1) == 0
    assert await b.peek(0x34) == 0x10
    assert await b.peek(0x30) == 2
