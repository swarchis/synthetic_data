import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.cycles = 0

    async def step(self):
        self.dut.PCLK.value = 0
        await Timer(5, unit="ns")
        self.dut.PCLK.value = 1
        await Timer(5, unit="ns")
        self.cycles += 1
        assert int(self.dut.PREADY.value) == 1

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        d.PRESETn.value = 0
        await Timer(2, unit="ns")
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.step()
        await self.step()
        d.PRESETn.value = 1
        await self.step()

    async def write(self, addr, value):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = value
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        await self.step()
        d.PENABLE.value = 1
        await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        await self.step()
        d.PENABLE.value = 1
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return value

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

    async def until(self, predicate, limit):
        for unused in range(limit):
            if predicate():
                return
            await self.step()
        assert False, "Timed out waiting for controller"


def status_value(busy, stall, tx, rx, count):
    return (
        (busy << 0)
        | (stall << 1)
        | ((tx == 8) << 2)
        | ((tx == 0) << 3)
        | ((rx == 8) << 4)
        | ((rx == 0) << 5)
        | (tx << 8)
        | (rx << 12)
        | (count << 16)
    )


def bits(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_and_errors(dut):
    b = Bench(dut)
    await b.reset()

    defaults = {
        0x00: 0,
        0x04: 4,
        0x08: 0x30101,
        0x0C: 0,
        0x10: 0,
        0x14: 0,
        0x18: 0,
        0x1C: 0,
        0x20: 0x28,
        0x24: 0x01000000,
        0x28: 0,
        0x2C: 0,
        0x30: 0,
        0x34: 0,
        0x38: 0x53460102,
        0x3C: 0,
        0xFFC: 0,
    }
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr]
        assert await b.peek(0xABCDE000 | addr | 3) == defaults[addr]

    rng = Random(832)
    masks = {
        0x04: 0xFF,
        0x08: 0x000F0F0F,
        0x0C: 0x0003F3FF,
        0x10: 0xFFFFFFFF,
        0x14: 0xFFFF,
        0x24: 0xFFFFFF0F,
        0x2C: 7,
    }
    for unused in range(5):
        for addr in masks:
            value = rng.getrandbits(32)
            if addr == 0x0C:
                value &= 0x7FFFFFFF
            await b.write(addr | 0x12000 | 2, value)
            assert await b.peek(addr) == (value & masks[addr])

    for addr in (0x20, 0x28, 0x38, 0x3C, 0x7F0):
        before = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == before

    await b.write(0x00, 0xFFFFF807)
    assert await b.peek(0x00) == 7
    await b.write(0x00, 0)
    await b.write(0x0C, 0x8000009F)
    assert await b.peek(0x34) == 8
    assert await b.peek(0x30) == 2
    assert (await b.peek(0x20) & 1) == 0
    assert await b.peek(0x0C) == 0x9F

    await b.write(0x34, 0)
    assert await b.peek(0x34) == 8
    await b.write(0x30, 2)
    assert await b.peek(0x34) == 8
    await b.write(0x34, 8)
    assert await b.peek(0x34) == 0

    await b.write(0x00, 1)
    await b.write(0x0C, 0x8000035A)
    assert await b.peek(0x34) == 8
    assert await b.peek(0x0C) == 0x35A
    await b.write(0x34, 0x1F)

    for index in range(8):
        await b.write(0x18, 0xAB00 + index)
        assert await b.peek(0x20) == status_value(0, 0, index + 1, 0, 0)
    await b.write(0x18, 0x77)
    assert await b.peek(0x34) == 1
    assert await b.peek(0x20) == status_value(0, 0, 8, 0, 0)
    assert await b.peek(0x18) == 0

    await b.write(0x00, 0x101)
    assert await b.peek(0x20) == status_value(0, 0, 0, 0, 0)
    assert await b.peek(0x00) == 1
    assert await b.peek(0x1C) == 0
    assert await b.peek(0x34) == 1
    assert await b.read(0x1C) == 0
    assert await b.peek(0x34) == 3
    assert await b.peek(0x30) == 2

    await b.write(0x2C, 2)
    assert int(dut.IRQ.value) == 0
    await b.step()
    assert int(dut.IRQ.value) == 1
    await b.write(0x34, 1)
    assert await b.peek(0x34) == 2
    assert int(dut.IRQ.value) == 1
    await b.write(0x34, 2)
    assert await b.peek(0x34) == 0
    assert int(dut.IRQ.value) == 1
    await b.step()
    assert int(dut.IRQ.value) == 0


async def checked_frame(b, opcode, amode, address, dummy, txdata, rxdata,
                        div, css, csh, mode, late, inject=False):
    d = b.dut
    writing = txdata is not None
    data = txdata if writing else rxdata
    prefix = bits(opcode, 8)
    if amode == 1:
        prefix += bits(address & 0xFFFFFF, 24)
    elif amode == 2:
        prefix += bits(address, 32)
    prefix += [0] * dummy
    cells = list(prefix)
    for byte in data:
        cells += bits(byte, 8) if writing else [0] * 8

    t = div + 1
    setup = css + 1
    total = (setup + 2 * len(cells) + csh + 1) * t
    samples = {}
    if not writing:
        for index, byte in enumerate(data):
            for bitindex, bit in enumerate(bits(byte, 8)):
                cell = len(prefix) + index * 8 + bitindex
                sample = (setup + 2 * cell + (2 if late else 1)) * t
                samples[sample - 2] = bit

    expected_sck = mode
    expected_mosi = 0
    txlevel = len(data) if writing else 0
    rxlevel = 0
    count = 0
    for n in range(total + 1):
        if n in samples:
            d.miso_i.value = samples[n]

        if inject:
            if n in (3, 7, 11):
                d.PSEL.value = 1
                d.PENABLE.value = 0
                d.PWRITE.value = 1
                if n == 3:
                    d.PADDR.value = 0x10
                    d.PWDATA.value = 0x12345678
                elif n == 7:
                    d.PADDR.value = 0x14
                    d.PWDATA.value = 0
                else:
                    d.PADDR.value = 0x0C
                    d.PWDATA.value = 0x000000EE
            elif n in (4, 8, 12):
                d.PENABLE.value = 1
            elif n in (5, 9, 13):
                d.PSEL.value = 0
                d.PENABLE.value = 0
                d.PWRITE.value = 0

        await b.step()
        if n > 0 and n % t == 0:
            q = n // t
            relative = q - setup
            if relative >= 0 and relative % 2 == 0:
                cell = relative // 2
                previous = cell - 1
                if previous >= len(prefix) and (previous - len(prefix)) % 8 == 7:
                    count += 1
                    if not writing:
                        rxlevel += 1
                if cell < len(cells):
                    expected_sck = 0
                    expected_mosi = cells[cell]
                    if writing and cell >= len(prefix) and (cell - len(prefix)) % 8 == 0:
                        txlevel -= 1
                else:
                    expected_sck = mode
            elif relative >= 0 and relative % 2 == 1 and relative // 2 < len(cells):
                expected_sck = 1

        if n == total:
            expected_mosi = 0
        assert int(d.cs_n_o.value) == (1 if n == total else 0), ("cs", n)
        assert int(d.sck_o.value) == expected_sck, ("sck", n)
        assert int(d.mosi_o.value) == expected_mosi, ("mosi", n)
        expected_status = status_value(0 if n == total else 1, 0, txlevel, rxlevel, count)
        assert await b.peek(0x20) == expected_status, ("status", n, expected_status)
        if n == total:
            assert await b.peek(0x30) == 1
        else:
            assert await b.peek(0x30) == 0


@cocotb.test()
async def serial_frames(dut):
    b = Bench(dut)
    cases = [
        (0x9F, 0, 0x12345678, 0, [], None, 0, 0, 0, 0, 0),
        (0x03, 1, 0xA563C719, 3, None, [0xA5, 0x3C, 0x81], 2, 1, 2, 0, 0),
        (0xEB, 2, 0xD4926B35, 15, None, [0x96, 0x69, 0xF0, 0x0F], 3, 2, 1, 1, 1),
        (0x02, 1, 0x1234ABCD, 1, [0x80, 0x01, 0xA6, 0x59], None, 1, 0, 3, 1, 0),
        (0xD8, 2, 0x87654321, 0, [0xFF, 0x00, 0xC3, 0x35, 0x72, 0x11, 0x8A, 0xE7], None, 2, 3, 0, 0, 1),
        (0xA7, 0, 0, 7, None, [0x00, 0xFF, 0xAA, 0x55, 0x12, 0x34, 0x56, 0x78], 2, 0, 0, 1, 0),
    ]
    for number, case in enumerate(cases):
        opcode, amode, address, dummy, txdata, rxdata, div, css, csh, mode, late = case
        await b.reset()
        await b.write(0x00, 1 | (mode << 1) | (late << 2))
        await b.write(0x04, div)
        await b.write(0x08, css | (csh << 8) | (2 << 16))
        await b.write(0x10, address)
        data = txdata if txdata is not None else rxdata
        await b.write(0x14, len(data))
        if txdata is not None:
            for byte in txdata:
                await b.write(0x18, byte)
        command = opcode | (amode << 8) | (dummy << 12)
        if txdata is not None:
            command |= 1 << 16
        await b.write(0x0C, command | 0x80000000)
        assert await b.peek(0x20) == status_value(1, 0, len(data) if txdata is not None else 0, 0, 0)
        assert int(dut.cs_n_o.value) == 1
        await checked_frame(
            b, opcode, amode, address, dummy, txdata, rxdata,
            div, css, csh, mode, late, inject=(number == 2)
        )
        if rxdata is not None:
            for index, byte in enumerate(rxdata):
                assert await b.peek(0x1C) == byte
                assert await b.read(0x1C) == byte
                assert await b.peek(0x20) == status_value(0, 0, 0, len(rxdata) - index - 1, len(rxdata))
        assert await b.peek(0x34) == 0


@cocotb.test()
async def stalls_busy_and_abort(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    await b.write(0x08, 0x00020200)
    await b.write(0x14, 2)
    await b.write(0x0C, 0x800100A5)
    await b.until(lambda: int(dut.cs_n_o.value) == 0, 10)

    await b.write(0x0C, 0x800003CC)
    assert await b.peek(0x34) == 4
    assert await b.peek(0x0C) == 0x3CC
    await b.until(lambda: int(dut.sck_o.value) == 0, 30)
    for unused in range(100):
        if (await b.peek(0x20)) & 2:
            break
        await b.step()
    else:
        assert False, "TX did not stall"
    assert await b.peek(0x20) == status_value(1, 1, 0, 0, 0)
    held_mosi = int(dut.mosi_o.value)
    for unused in range(12):
        await b.step()
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == held_mosi
        assert await b.peek(0x20) == status_value(1, 1, 0, 0, 0)

    await b.write(0x18, 0xD3)
    for unused in range(100):
        value = await b.peek(0x20)
        if (value >> 16) == 1 and (value & 2):
            break
        await b.step()
    else:
        assert False, "Second data byte did not stall"
    assert await b.peek(0x20) == status_value(1, 1, 0, 0, 1)

    await b.write(0x00, 0x401)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    assert (await b.peek(0x20) & 1) == 1
    for unused in range(5):
        await b.step()
        assert int(dut.cs_n_o.value) == 0
    await b.step()
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x20) & 1) == 0
    assert await b.peek(0x34) == 0x14
    assert await b.peek(0x30) == 2
    assert (await b.peek(0x20) >> 16) == 1

    await b.write(0x34, 0x1F)
    await b.write(0x00, 0x401)
    assert await b.peek(0x34) == 0


@cocotb.test()
async def polling(dut):
    b = Bench(dut)
    for matched in (False, True):
        await b.reset()
        dut.miso_i.value = 1 if matched else 0
        await b.write(0x00, 1)
        await b.write(0x04, 1)
        css = 1
        csh = 2
        csd = 2
        interval = 15
        await b.write(0x08, css | (csh << 8) | (csd << 16))
        await b.write(0x14, 0x1234)
        await b.write(0x24, (interval << 16) | (3 << 8) | 0x0B)
        await b.write(0x2C, 5)
        await b.write(0x0C, 0x80030005)

        frames = 1 if matched else 3
        t = 2
        byte_end = (css + 1 + 2 * 16) * t
        frame_end = (css + 2 * 16 + csh + 2) * t
        gap = max((csd + 1) * t, interval)
        for frame in range(frames):
            for n in range(frame_end + 1):
                await b.step()
                received = frame + (1 if n >= byte_end else 0)
                done = frame == frames - 1 and n == frame_end
                assert int(dut.cs_n_o.value) == (1 if n == frame_end else 0)
                assert await b.peek(0x20) == status_value(0 if done else 1, 0, 0, 0, received)
                last = (0xFF if matched else 0) if received else 0
                assert await b.peek(0x28) == (received << 8) | last
                expected_int = (1 if matched else 4) if done else 0
                assert await b.peek(0x30) == expected_int
            if frame != frames - 1:
                for unused in range(gap - 1):
                    await b.step()
                    assert int(dut.cs_n_o.value) == 1
                    assert (await b.peek(0x20) & 1) == 1
        assert int(dut.IRQ.value) == 0
        await b.step()
        assert int(dut.IRQ.value) == 1
        await b.write(0x30, 5)
        assert await b.peek(0x30) == 0
        await b.step()
        assert int(dut.IRQ.value) == 0
        assert await b.peek(0x34) == 0
