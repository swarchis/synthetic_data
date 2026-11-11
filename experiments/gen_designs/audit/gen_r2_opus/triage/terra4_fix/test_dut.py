import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def init(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        await Timer(2, unit="ns")
        await self.edge()
        await self.edge()
        d.PRESETn.value = 1
        await self.edge()

    async def edge(self, addr=0, data=0, sel=0, enable=0, write=0, miso=None):
        d = self.dut
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PADDR.value = addr
        d.PWDATA.value = data
        if miso is not None:
            d.miso_i.value = miso
        await Timer(2, unit="ns")
        d.PCLK.value = 1
        await Timer(2, unit="ns")
        d.PCLK.value = 0
        await Timer(2, unit="ns")
        assert int(d.PREADY.value) == 1

    async def wr(self, addr, data):
        await self.edge(addr, data, 1, 1, 1)

    async def rd(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.edge(addr, 0, 1, 1, 0)
        return value

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

    async def wait_idle(self, limit=10000):
        for _ in range(limit):
            if not (await self.peek(0x20)) & 1:
                return
            await self.edge()
        assert False, "command did not finish"


def bits(value, width):
    return [(value >> n) & 1 for n in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_and_errors(dut):
    b = Bench(dut)
    await b.init()

    defaults = {
        0x00: 0,
        0x04: 4,
        0x08: 0x00030101,
        0x0c: 0,
        0x10: 0,
        0x14: 0,
        0x18: 0,
        0x1c: 0,
        0x20: 0x28,
        0x24: 0x01000000,
        0x28: 0,
        0x2c: 0,
        0x30: 0,
        0x34: 0,
        0x38: 0x53460102,
        0x3c: 0,
        0xffc: 0,
    }
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr]

    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0

    # Incomplete APB transfers have no write effect.
    await b.edge(0x04, 0xa5, 1, 0, 1)
    await b.edge(0x04, 0xa5, 0, 1, 1)
    await b.edge(0x04, 0xa5, 1, 1, 0)
    assert await b.peek(0x04) == 4

    cases = [
        (0x00, 0xfffff8ff, 0x7),
        (0x04, 0xffffab96, 0x96),
        (0x08, 0xffffffff, 0x000f0f0f),
        (0x0c, 0x7fffffff, 0x0003f3ff),
        (0x10, 0x89abcdef, 0x89abcdef),
        (0x14, 0xdeadbeef, 0xbeef),
        (0x24, 0xffffffff, 0xffffff0f),
        (0x2c, 0xffffffff, 7),
    ]
    for addr, value, expected in cases:
        await b.wr(addr | 0x12345003, value)
        assert await b.peek(addr) == expected
        assert await b.peek(addr | 0xabcde002) == expected

    for addr in (0x20, 0x28, 0x38, 0x3c, 0xffc):
        before = await b.peek(addr)
        await b.wr(addr, 0xffffffff)
        assert await b.peek(addr) == before

    # PRDATA is independent of all three APB control signals.
    for sel in (0, 1):
        for enable in (0, 1):
            for write in (0, 1):
                dut.PSEL.value = sel
                dut.PENABLE.value = enable
                dut.PWRITE.value = write
                dut.PADDR.value = 0x38
                await Timer(1, unit="ns")
                assert int(dut.PRDATA.value) == 0x53460102

    # Invalid start while disabled, then invalid address mode while enabled.
    await b.wr(0x00, 0)
    await b.wr(0x0c, 0x8000009f)
    assert await b.peek(0x34) == 8
    assert (await b.peek(0x20)) & 1 == 0
    assert await b.peek(0x0c) == 0x9f
    await b.wr(0x34, 8)
    await b.wr(0x00, 1)
    await b.wr(0x0c, 0x80000355)
    assert await b.peek(0x34) == 8
    assert await b.peek(0x0c) == 0x355

    # ERR is derived from ERRSRC, and IRQ is registered.
    await b.wr(0x2c, 2)
    await b.edge()
    assert await b.peek(0x30) == 2
    assert int(dut.IRQ.value) == 1
    await b.wr(0x30, 2)
    assert await b.peek(0x34) == 8
    await b.wr(0x34, 0)
    assert await b.peek(0x34) == 8
    await b.wr(0x34, 8)
    assert await b.peek(0x30) == 0
    assert int(dut.IRQ.value) == 1
    await b.edge()
    assert int(dut.IRQ.value) == 0

    # RXDATA only pops or flags underflow on an actual read transfer.
    assert await b.peek(0x1c) == 0
    await b.edge(0x1c, 0, 1, 0, 0)
    await b.edge(0x1c, 0, 0, 1, 0)
    assert await b.peek(0x34) == 0
    assert await b.rd(0x1f) == 0
    assert await b.peek(0x34) == 2
    await b.wr(0x34, 2)

    # Full FIFO, overflow, flush, and write-only action bits.
    for n in range(8):
        await b.wr(0x18, 0x100 + n)
    status = await b.peek(0x20)
    assert (status & 0xf0c) == 0x804
    await b.wr(0x18, 0xee)
    assert await b.peek(0x34) == 1
    assert (await b.peek(0x20)) & 0xf00 == 0x800
    await b.wr(0x00, 0x101)
    assert await b.peek(0x00) == 1
    assert (await b.peek(0x20)) & 0xf0c == 8
    await b.wr(0x34, 1)
    assert await b.peek(0x34) == 0

    # Asynchronous reset, without a clock edge.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await b.peek(0x04) == 4
    assert await b.peek(0x20) == 0x28


async def checked_frame(b, mode, late, div, css, csh, opcode, amode,
                        address, dummy, direction, payload, changes=None):
    d = b.dut
    length = len(payload)
    await b.wr(0x00, 1 | (mode << 1) | (late << 2))
    await b.wr(0x04, div)
    await b.wr(0x08, css | (csh << 8))
    await b.wr(0x10, address)
    await b.wr(0x14, length)
    if direction:
        for value in payload:
            await b.wr(0x18, value)

    command = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await b.wr(0x0c, 0x80000000 | command)
    assert (await b.peek(0x20)) & 1
    assert int(d.cs_n_o.value) == 1
    await b.edge()
    assert int(d.cs_n_o.value) == 0

    prefix = bits(opcode, 8)
    if amode == 1:
        prefix += bits(address & 0xffffff, 24)
    elif amode == 2:
        prefix += bits(address, 32)
    prefix += [0] * dummy
    serial = prefix[:]
    if direction:
        for value in payload:
            serial += bits(value, 8)
    else:
        serial += [0] * (8 * length)

    t = div + 1
    setup = (css + 1) * t
    hold = setup + 2 * len(serial) * t
    end = hold + (csh + 1) * t
    current_mode = mode
    changes = changes or {}

    for offset in range(1, end + 1):
        miso = 0
        if not direction and offset >= setup:
            cell = (offset - setup) // (2 * t)
            data_cell = cell - len(prefix)
            if 0 <= data_cell < 8 * length:
                miso = (payload[data_cell // 8] >> (7 - data_cell % 8)) & 1

        if offset in changes:
            addr, value = changes[offset]
            await b.edge(addr, value, 1, 1, 1, miso)
            if addr == 0:
                current_mode = (value >> 1) & 1
        else:
            await b.edge(miso=miso)

        if offset == end:
            assert int(d.cs_n_o.value) == 1
            assert int(d.sck_o.value) == current_mode
            assert int(d.mosi_o.value) == 0
        else:
            assert int(d.cs_n_o.value) == 0
            if offset < setup:
                expected_sck = mode
                expected_mosi = 0
            elif offset < hold:
                cell = (offset - setup) // (2 * t)
                phase = (offset - setup) % (2 * t)
                expected_sck = 0 if phase < t else 1
                expected_mosi = serial[cell]
            else:
                expected_sck = mode
                expected_mosi = serial[-1]
            assert int(d.sck_o.value) == expected_sck, ("sck", offset)
            assert int(d.mosi_o.value) == expected_mosi, ("mosi", offset)

        completed = 0
        for n in range(1, length + 1):
            if offset >= setup + 2 * (len(prefix) + 8 * n) * t:
                completed += 1
        status = await b.peek(0x20)
        assert status >> 16 == completed, ("count", offset, status)
        assert (status & 1) == (0 if offset == end else 1)
        assert (status & 2) == 0

    assert await b.peek(0x30) & 1
    if direction:
        assert (await b.peek(0x20)) & 0xf00 == 0
    else:
        assert ((await b.peek(0x20)) >> 12) & 15 == length
        for value in payload:
            assert await b.peek(0x1c) == value
            assert await b.rd(0x1c) == value
        assert await b.peek(0x1c) == 0
    await b.wr(0x30, 1)


@cocotb.test()
async def precise_frames(dut):
    b = Bench(dut)
    await b.init()
    await checked_frame(b, 0, 0, 0, 0, 0, 0x9f, 0, 0, 0, 1, [])
    await checked_frame(b, 1, 0, 1, 2, 3, 0xa5, 1, 0xdeadbabe,
                        5, 1, [0x96, 0x3c, 0xe1])
    await checked_frame(b, 0, 0, 3, 1, 0, 0x03, 2, 0x81234567,
                        3, 0, [0x96, 0x3c, 0xe1])
    await checked_frame(b, 1, 1, 3, 0, 2, 0xeb, 1, 0x91a2b3c4,
                        7, 0, [0x81, 0x55, 0x7e])
    # Writes during the frame affect neither the active command nor its
    # captured timing. MODE does affect SCK when chip select rises.
    await checked_frame(
        b, 0, 0, 2, 1, 1, 0x12, 2, 0x76543210, 2, 1, [0xa6, 0x59],
        {2: (0x04, 7), 3: (0x08, 0x000f0f0f),
         4: (0x00, 3), 5: (0x10, 0), 6: (0x14, 0),
         7: (0x0c, 0x000000ee)}
    )


@cocotb.test()
async def fifo_stalls_and_abort(dut):
    b = Bench(dut)
    await b.init()
    await b.wr(0x00, 1)
    await b.wr(0x04, 2)
    await b.wr(0x08, 0x00000100)
    await b.wr(0x14, 1)
    await b.wr(0x0c, 0x800100a5)

    # Starting again while busy stores CMD but cannot alter the active command.
    await b.wr(0x0c, 0x8000003c)
    assert await b.peek(0x34) == 4
    assert await b.peek(0x0c) == 0x3c

    for _ in range(300):
        if (await b.peek(0x20)) & 2:
            break
        await b.edge()
    else:
        assert False, "TX did not stall"
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    for _ in range(12):
        await b.edge()
        assert (await b.peek(0x20)) & 2
        assert int(dut.sck_o.value) == 0

    await b.wr(0x18, 0x96)
    observed = []
    previous_sck = int(dut.sck_o.value)
    for _ in range(500):
        await b.edge()
        sck = int(dut.sck_o.value)
        if previous_sck == 0 and sck == 1:
            observed.append(int(dut.mosi_o.value))
        previous_sck = sck
        if int(dut.cs_n_o.value):
            break
    else:
        assert False, "TX command did not finish"
    assert observed == bits(0x96, 8)
    assert (await b.peek(0x20)) >> 16 == 1
    assert await b.peek(0x30) == 3
    await b.wr(0x34, 4)
    await b.wr(0x30, 1)

    # Nine reads fill RX and pause before the ninth byte.
    await b.wr(0x14, 9)
    await b.wr(0x0c, 0x80000003)
    for _ in range(3000):
        await b.edge(miso=1)
        status = await b.peek(0x20)
        if status & 2:
            break
    else:
        assert False, "RX did not stall"
    assert (status >> 16) == 8
    assert ((status >> 12) & 15) == 8
    assert status & 0x10
    for _ in range(8):
        await b.edge(miso=1)
        assert (await b.peek(0x20)) & 2
    assert await b.rd(0x1c) == 0xff
    await b.wait_idle()
    status = await b.peek(0x20)
    assert status >> 16 == 9
    assert ((status >> 12) & 15) == 8
    for _ in range(8):
        assert await b.rd(0x1c) == 0xff
    assert (await b.peek(0x20)) & 0x20

    # Abort a paused frame. Hold timing restarts at the abort edge.
    await b.wr(0x30, 1)
    await b.wr(0x14, 1)
    await b.wr(0x0c, 0x80010002)
    for _ in range(300):
        if (await b.peek(0x20)) & 2:
            break
        await b.edge()
    else:
        assert False, "second TX did not stall"
    await b.wr(0x00, 0x401)
    assert int(dut.cs_n_o.value) == 0
    assert (await b.peek(0x20)) & 1
    # CSH=1, T=3: six cycles from abort to deselection.
    for _ in range(5):
        await b.edge()
        assert int(dut.cs_n_o.value) == 0
    await b.edge()
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x20)) & 1 == 0
    assert await b.peek(0x34) == 0x10
    assert await b.peek(0x30) == 2


@cocotb.test()
async def polling_and_interrupts(dut):
    b = Bench(dut)
    await b.init()
    await b.wr(0x00, 1)
    await b.wr(0x04, 1)
    # CSS=0, CSH=0, CSD=2; T=2, so D=6.
    await b.wr(0x08, 0x00020000)
    await b.wr(0x2c, 4)
    # Bit 3 must become 1. Three zero status bytes cause timeout.
    await b.wr(0x24, (13 << 16) | (3 << 8) | 0x0b)
    await b.wr(0x14, 0x1234)
    await b.wr(0x0c, 0x80030005)
    # Altering POLLCFG while busy must not alter this command.
    await b.wr(0x24, 0)
    falls = []
    rises = []
    previous = int(dut.cs_n_o.value)
    print("AUDIT cs_n_o after POLLCFG write (edge L+1):", previous)
    if previous == 0:
        falls.append(-1)  # AUDIT FIX: cs_n_o fell at L+1, the POLLCFG write edge, before monitoring started
    for cycle in range(2000):
        await b.edge(miso=0)
        cs = int(dut.cs_n_o.value)
        if previous == 1 and cs == 0:
            falls.append(cycle)
        if previous == 0 and cs == 1:
            rises.append(cycle)
        previous = cs
        if len(rises) == 3:
            break
    else:
        assert False, "poll timeout did not finish"
    assert len(falls) == 3
    assert falls[1] - rises[0] == 13
    assert falls[2] - rises[1] == 13
    # Each frame has 8 opcode and 8 data cells.
    for n in range(3):
        assert rises[n] - falls[n] == (1 + 2 * 16 + 1) * 2
    assert await b.peek(0x28) == 0x0300
    assert (await b.peek(0x20)) >> 16 == 3
    assert (await b.peek(0x20)) & 1 == 0
    assert await b.peek(0x30) == 4
    assert int(dut.IRQ.value) == 0
    await b.edge()
    assert int(dut.IRQ.value) == 1
    await b.wr(0x30, 4)
    assert int(dut.IRQ.value) == 1
    await b.edge()
    assert int(dut.IRQ.value) == 0

    # Match takes precedence over MAXPOLL on the first read.
    await b.wr(0x24, (1 << 8) | 0x0f)
    await b.wr(0x0c, 0x80020005)
    for _ in range(500):
        await b.edge(miso=1)
        if not ((await b.peek(0x20)) & 1):
            break
    else:
        assert False, "matching poll did not finish"
    assert await b.peek(0x28) == 0x01ff
    assert (await b.peek(0x20)) >> 16 == 1
    assert await b.peek(0x30) == 1
    assert ((await b.peek(0x20)) >> 12) & 15 == 0
