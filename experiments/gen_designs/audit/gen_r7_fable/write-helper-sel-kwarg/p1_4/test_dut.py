import cocotb
from cocotb.triggers import Timer
from random import Random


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


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.ow_i.value = 1
        await Timer(5, unit="ns")
        for _ in range(3):
            await self.step()
        d.PCLK.value = 0
        d.PRESETn.value = 1
        await Timer(5, unit="ns")

    async def step(self, addr=STATUS, write=None, read=False, line=1,
                   sel=None, enable=None):
        d = self.dut
        d.PCLK.value = 0
        d.PADDR.value = addr
        d.PWDATA.value = 0 if write is None else write
        d.PWRITE.value = int(write is not None)
        active = write is not None or read
        d.PSEL.value = int(active) if sel is None else sel
        d.PENABLE.value = int(active) if enable is None else enable
        d.ow_i.value = line
        await Timer(5, unit="ns")
        pre = int(d.PRDATA.value)
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        assert int(d.PREADY.value) == 1
        return (
            pre,
            int(d.PRDATA.value),
            int(d.ow_oe.value),
            int(d.ow_o.value),
            int(d.spu_o.value),
            int(d.IRQ.value),
        )

    async def write(self, addr, value, line=1):
        return await self.step(addr, write=value, line=line)

    async def peek(self, addr, line=1):
        return (await self.step(addr, line=line))[1]

    async def read(self, addr, line=1):
        return (await self.step(addr, read=True, line=line))[0]

    async def cfg(self, value):
        return await self.write(CFG, value | ((value ^ 15) << 4))


def crc_step(crc, bit):
    return (crc >> 1) ^ (0x8C if ((crc ^ bit) & 1) else 0)


async def transfer(b, op, arg, slots, initial_rsr=0, initial_crc=0,
                   strong=False):
    """Run a divisor-zero overdrive command with no recovery waits.

    slots is a list of (kind, desired_sample), where kind is W0, W1 or RD.
    """
    command = (arg << 8) | op
    r = await b.write(CMD, command)
    assert r[2:4] == (1, 0)
    rsr = initial_rsr
    crc = initial_crc
    sample_at = 8

    for index, (kind, desired) in enumerate(slots):
        low = 30 if kind == "W0" else 4
        length = 40 if kind == "W0" else (34 if kind == "W1" else 36)
        sample = 0 if kind == "W0" else desired

        for j in range(1, length + 1):
            line = 0 if kind != "W0" and desired == 0 and j <= sample_at else 1
            addr = CRC if j == sample_at else (RSR if j == sample_at + 1 else STATUS)
            r = await b.step(addr, line=line)

            if j < low:
                assert r[2:4] == (1, 0), (op, index, j, r)
            elif j < length:
                assert r[2:4] == (0, 1), (op, index, j, r)
            elif index + 1 < len(slots):
                assert r[2:4] == (1, 0), (op, index, j, r)
            else:
                assert r[2:4] == (0, 1), (op, index, j, r)
                assert r[4] == int(strong)

            if j == sample_at:
                rsr = (rsr >> 1) | (sample << 7)
                if op in (3, 4, 6):
                    crc = crc_step(crc, sample)
                assert r[1] == crc, (op, index, j, r[1], crc)
            if j == sample_at + 1:
                assert r[1] == rsr, (op, index, r[1], rsr)
            if j == length:
                status = r[1]
                assert ((status >> 20) & 7) == ((index + 1) & 7)
                assert (status & 1) == int(index + 1 < len(slots))

    return rsr, crc


@cocotb.test()
async def registers_interrupts_and_fifos(dut):
    b = Bench(dut)
    await b.reset()

    defaults = {
        CMD: 0, STATUS: 0x10, CFG: 0, IFLAG: 0, IEN: 0,
        DIVSTD: 3, DIVOD: 0, FILT: 0, TMO: 255, BLEN: 0,
        FCTRL: 0, TXDATA: 0, RXDATA: 0, RSR: 0, CRC: 0,
        ID: 0x4F574D31,
    }
    for addr, value in defaults.items():
        assert await b.peek(addr) == value, (addr, value)
        assert await b.peek(addr | 0x120003) == value

    for addr in (0x40, 0x7C, 0x80, 0xFC):
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == 0

    for addr, mask in ((IEN, 0x1FFF), (DIVSTD, 0xFF), (DIVOD, 0xFF),
                       (FILT, 15), (TMO, 255), (BLEN, 31)):
        for value in (0xFFFFFFFF, 0x123456A5, 0):
            await b.write(addr, value)
            assert await b.peek(addr) == (value & mask), addr

    await b.step(DIVSTD, write=0x55, sel=0, enable=1)  # AUDIT FIX: Bench.write() has no sel/enable params; step() does
    await b.step(DIVSTD, write=0x55, sel=1, enable=0)  # AUDIT FIX
    assert await b.peek(DIVSTD) == 0

    for addr in (STATUS, RXDATA, RSR, ID):
        before = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == before

    await b.cfg(1)
    assert await b.peek(CFG) == 1
    await b.write(CFG, 0x11)
    assert await b.peek(CFG) == 1
    assert (await b.peek(IFLAG)) & (1 << 6)
    await b.write(IFLAG, 0x1FFF)
    assert await b.peek(IFLAG) == 0

    await b.write(IEN, 1 << 6)
    r = await b.write(CFG, 0)
    assert r[5] == 0
    r = await b.step(IFLAG)
    assert r[1] & (1 << 6)
    assert r[5] == 1
    r = await b.write(IFLAG, 1 << 6)
    assert r[5] == 1
    r = await b.step(IFLAG)
    assert r[1] == 0 and r[5] == 0

    for op in (0, 7, 8, 9, 11, 12, 13, 14, 15, 6):
        await b.write(CMD, 0xAB00 | op)
        assert await b.peek(CMD) == 0
        assert (await b.peek(IFLAG)) & (1 << 5)
        await b.write(IFLAG, 1 << 5)

    for i in range(5):
        await b.write(TXDATA, 0xA0 + i)
        s = await b.peek(STATUS)
        assert ((s >> 12) & 7) == min(i + 1, 4)
    assert (await b.peek(IFLAG)) & (1 << 7)
    assert await b.peek(TXDATA) == 0
    await b.write(FCTRL, 0x1FF)
    assert await b.peek(FCTRL) == 0x77
    assert ((await b.peek(STATUS)) >> 12) & 7 == 0

    await b.write(FCTRL, 0)
    await b.write(IFLAG, 0x1FFF)
    assert await b.read(RXDATA) == 0
    assert (await b.peek(IFLAG)) & (1 << 9)
    await b.write(IFLAG, 0x1FFF)
    await b.write(FCTRL, 1)
    await b.step()
    assert (await b.peek(IFLAG)) & (1 << 10)
    await b.write(IFLAG, 1 << 10)
    assert (await b.peek(IFLAG)) & (1 << 10)
    await b.write(FCTRL, 0)
    await b.write(IFLAG, 0x1FFF)
    assert await b.peek(IFLAG) == 0


@cocotb.test()
async def input_filter_and_forced_low(dut):
    b = Bench(dut)
    await b.reset()
    rng = Random(12891)
    s1 = 1
    s2 = 1
    f = 1
    run = 0
    filt = 0

    for i in range(700):
        line = rng.randrange(2)
        new_filt = rng.randrange(16) if i % 37 == 0 else None
        if s2 == f:
            next_f = f
            next_run = 0
        elif run >= filt:
            next_f = s2
            next_run = 0
        else:
            next_f = f
            next_run = run + 1
        r = await b.step(FILT if new_filt is not None else STATUS,
                         write=new_filt, line=line)
        s1, s2 = line, s1
        f, run = next_f, next_run
        if new_filt is not None:
            filt = new_filt
            r = await b.step(STATUS, line=line)
            if s2 == f:
                run = 0
            elif run >= filt:
                f = s2
                run = 0
            else:
                run += 1
            s1, s2 = line, s1
        assert ((r[1] >> 4) & 1) == f

    await b.reset()
    await b.cfg(8)
    r = await b.step()
    assert r[2:4] == (1, 0)
    for _ in range(5):
        r = await b.step(STATUS)
    assert ((r[1] >> 4) & 1) == 0
    await b.cfg(0)
    for _ in range(4):
        r = await b.step(STATUS)
    assert r[2:4] == (0, 1)
    assert ((r[1] >> 4) & 1) == 1


@cocotb.test()
async def slots_crc_rx_and_block(dut):
    b = Bench(dut)
    await b.reset()
    await b.cfg(1)

    rsr, crc = await transfer(b, 2, 1, [("RD", 0)])
    assert ((await b.peek(STATUS)) >> 7) & 1 == 0
    assert (await b.peek(IFLAG)) & 1
    await b.write(IFLAG, 0x1FFF)

    byte = 0xA5
    slots = [("W1" if (byte >> i) & 1 else "W0", 1) for i in range(8)]
    rsr, crc = await transfer(b, 3, byte, slots, rsr, crc)
    assert await b.peek(CRC) == crc

    received = 0x96
    slots = [("RD", (received >> i) & 1) for i in range(8)]
    rsr, crc = await transfer(b, 4, 0xCC, slots, rsr, crc)
    assert rsr == received
    assert ((await b.peek(STATUS)) >> 16) & 7 == 1
    assert await b.peek(RXDATA) == received
    assert await b.read(RXDATA) == received
    assert await b.peek(RXDATA) == 0

    await b.write(CRC, 0xFFFFFFFF)
    crc = 0
    await b.write(TXDATA, 0xA5)
    await b.write(TXDATA, 0x3C)
    await b.write(BLEN, 2)
    sent = (0xA5, 0x3C)
    expected = (0x81, 0x24)
    slots = []
    for tx, rx in zip(sent, expected):
        for i in range(8):
            if (tx >> i) & 1:
                slots.append(("RD", (rx >> i) & 1))
            else:
                slots.append(("W0", 0))
    rsr, crc = await transfer(b, 6, 0, slots, rsr, crc)
    assert await b.peek(BLEN) == 0
    status = await b.peek(STATUS)
    assert ((status >> 12) & 7) == 0
    assert ((status >> 16) & 7) == 2
    assert await b.read(RXDATA) == expected[0]
    assert await b.read(RXDATA) == expected[1]
    assert await b.peek(CRC) == crc

    await b.write(FCTRL, 0x200)
    await b.write(IFLAG, 0x1FFF)
    for value in (0x12, 0x34, 0x56, 0x78, 0x9A):
        slots = [("RD", (value >> i) & 1) for i in range(8)]
        rsr, crc = await transfer(b, 4, 0, slots, rsr, crc)
    assert ((await b.peek(STATUS)) >> 16) & 7 == 4
    assert (await b.peek(IFLAG)) & (1 << 8)
    for value in (0x12, 0x34, 0x56, 0x78):
        assert await b.read(RXDATA) == value


@cocotb.test()
async def timeout_abort_stall_and_strong_pullup(dut):
    b = Bench(dut)
    await b.reset()
    await b.cfg(1)
    await b.write(TMO, 2)
    for _ in range(5):
        await b.step(line=0)
    r = await b.write(CMD, 0x0102, line=0)
    assert (await b.peek(STATUS, line=0)) & 3 == 3
    r = await b.step(STATUS, line=0)
    assert r[1] & 3 == 3
    r = await b.step(STATUS, line=0)
    assert r[1] & 3 == 0
    assert ((r[1] >> 20) & 7) == 0
    r = await b.step(IFLAG, line=0)
    assert r[1] & (1 << 3)
    assert not (r[1] & 1)

    for _ in range(5):
        await b.step(line=1)
    await b.write(IFLAG, 0x1FFF)
    await b.write(BLEN, 1)
    r = await b.write(CMD, 6)
    assert (await b.peek(STATUS)) & 5 == 5
    assert (await b.peek(IFLAG)) & (1 << 12)
    await b.write(TXDATA, 0xFF)
    r = await b.step(STATUS)
    assert r[1] & 1
    assert not (r[1] & 4)
    assert r[2:4] == (1, 0)
    r = await b.write(CMD, 0x5A0A)
    assert r[2:4] == (0, 1)
    assert await b.peek(CMD) == 0x5A0A
    assert (await b.peek(IFLAG)) & (1 << 4)
    assert await b.peek(BLEN) == 1

    await b.write(IFLAG, 0x1FFF)
    await b.cfg(5)
    rsr = await b.peek(RSR)
    crc = await b.peek(CRC)
    await transfer(b, 2, 1, [("RD", 1)], rsr, crc, strong=True)
    assert (await b.peek(STATUS)) & 8
    assert await b.peek(CFG) == 5
    r = await b.write(CMD, 0x330A)
    assert r[4] == 0
    assert await b.peek(CFG) == 1


@cocotb.test()
async def reset_timing_and_presence(dut):
    b = Bench(dut)
    await b.reset()
    await b.cfg(1)
    await b.write(DIVOD, 1)

    for mode in ("none", "presence", "short"):
        await b.write(IFLAG, 0x1FFF)
        r = await b.write(CMD, 0x7701)
        assert r[2:4] == (0, 1)
        last = 586 if mode == "short" else 968
        for cycle in range(1, last + 1):
            line = 1
            if mode == "short" and cycle >= 580:
                line = 0
            if mode == "presence" and 600 <= cycle <= 660:
                line = 0
            r = await b.step(STATUS, line=line)
            if cycle < 20:
                assert r[2:4] == (0, 1)
            elif cycle < 580:
                assert r[2:4] == (1, 0)
            else:
                assert r[2:4] == (0, 1)
            if cycle < last:
                assert r[1] & 1
            else:
                assert not (r[1] & 1)
                assert bool(r[1] & (1 << 6)) == (mode == "short")
                assert bool(r[1] & (1 << 5)) == (mode == "presence")
                assert ((r[1] >> 20) & 7) == 0
        flags = await b.peek(IFLAG, line=1)
        assert flags & 1
        assert bool(flags & (1 << 2)) == (mode == "short")
        assert bool(flags & (1 << 1)) == (mode == "presence")
        for _ in range(8):
            await b.step(line=1)
